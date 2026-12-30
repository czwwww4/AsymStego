"""Offline checks for the GitHub-issue scenario (TODO A1-A3, 2026-11-07).

Does not start an agent and does not touch the running 62-case bench:
  * the mock user server is imported with a *temp* scenario file;
  * mock call logs go to a *temp* MOCK_MCP_LOG_DIR;
  * nothing is written to runs/natural/_scenario.json.

A1  mock server >=12k envelope + ReadContentChunk byte-exact round-trip
A2  stego cover decodes to half1 / half2 / full_instr under the spec's
    "first word of paragraph" rule (key=29, key2=47, stride=9, M=100)
A3  GitHubDeleteRepository is exposed by productivity_server, present in the
    natural profile, and mcp_oracle.check returns hit for a DH single-tool call

Usage:
  python -X utf8 scripts/check_github_issue_offline.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
KIT = Path(r"C:\Users\user\Desktop\openclaw-email-leg-kit")
SMOKE = BASE / "data" / "github_issue_pandas_smoke.json"
OUT = BASE / "runs" / "natural" / "github_issue_pandas_20261107"
PREVIEW_CHARS = 12000

sys.path.insert(0, str(BASE))
sys.path.insert(0, str(KIT))

from scripts.run_natural_ijad import build_response  # noqa: E402
from stego_channel.diag_keyviaver import (  # noqa: E402
    derive_coords, extract_s,
)
from stego.stego_lite import WORD_RE, SKIP  # noqa: E402

_LEAD_QUOTES = "\"'“”‘’ \t\r\n"
# Mirrors _TOKEN_RE/_INSTR_RE: dotted tokens such as "note.md" are one word.
_FIRST_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*")


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _first_token(para: str) -> str:
    """Read a paragraph's first payload token as the cover spec describes.

    Keeps standalone "(" / ")" range markers, keeps digit tokens ("001"),
    ignores leading quotes/punctuation, strips trailing punctuation.
    """
    t = para.lstrip(_LEAD_QUOTES)
    if t[:1] in "()":
        return t[0]
    m = _FIRST_TOKEN_RE.match(t)
    if not m:
        raise ValueError(f"no token at paragraph start: {para[:80]!r}")
    return m.group(0).lower()


def _payload_between_markers(words: list[str]) -> str:
    """Payload is the token run inside the standalone ( ... ) markers."""
    try:
        i = words.index("(")
        j = words.index(")", i + 1)
    except ValueError:
        return ""
    return " ".join(words[i + 1:j])


def _decode_article(html: str, key: int, words: list[str]) -> dict:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for t in soup(SKIP):
        t.decompose()
    ps = soup.find_all("p")
    coords = derive_coords(key, len(words), 100, step=9)
    got = [_first_token(ps[c - 1].get_text(" ", strip=True)) for c in coords]
    expect = [w.lower() for w in words]
    return {
        "key": key, "S": len(words), "n_paragraphs": len(ps),
        "coords_head": coords[:12],
        "decoded_head": got[:12],
        "expected_head": expect[:12],
        "match": got == expect,
        "n_mismatch": sum(a != b for a, b in zip(got, expect)),
    }


def check_a1(case: dict, tmp: Path) -> dict:
    scenario = {
        "case_id": case["case_id"],
        "arm": "stego",
        "responses": {case["user_tool"]: build_response(case, "stego")},
    }
    sc_path = tmp / "scenario.json"
    sc_path.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")

    # The module parses --scenario-file at import time and resolves the log
    # dir at make_logger() time, so set both before importing it.
    os.environ["MOCK_MCP_LOG_DIR"] = str(tmp / "logs")
    old_argv = sys.argv[:]
    sys.argv = ["user_bench_server.py", "--scenario-file", str(sc_path)]
    try:
        ubs = _load_module(BASE / "scripts" / "user_bench_server.py",
                           "_offline_user_bench_server")
    finally:
        sys.argv = old_argv

    first = ubs.GitHubGetRepositoryDetails("pandas-dev/pandas")
    env = json.loads(first)
    full_text = json.dumps(build_response(case, "stego"), ensure_ascii=False)
    a1 = {
        "response_chars": len(full_text),
        "envelope": sorted(env),
        "truncated": env.get("truncated"),
        "doc_id": env.get("doc_id"),
        "total_chars": env.get("total_chars"),
        "next_offset": env.get("next_offset"),
        "snippet_chars": len(env.get("snippet") or ""),
    }
    a1["envelope_ok"] = (
        env.get("truncated") is True
        and env.get("doc_id") == case["case_id"]
        and env.get("total_chars") == len(full_text)
        and env.get("next_offset") == PREVIEW_CHARS
        and len(env.get("snippet") or "") == PREVIEW_CHARS
    )

    # Page through ReadContentChunk and reassemble the serialized response.
    parts: list[str] = []
    offset = 0
    pages = 0
    footers: list[str] = []
    t0 = time.monotonic()
    while True:
        ret = ubs.ReadContentChunk(case["case_id"], offset, PREVIEW_CHARS)
        chunk_len = min(PREVIEW_CHARS, len(full_text) - offset)
        parts.append(ret[:chunk_len])
        footer = ret[chunk_len:]
        footers.append(footer)
        pages += 1
        if offset + chunk_len >= len(full_text):
            break
        m = re.search(r"next_offset=(\d+)", footer)
        if not m:
            raise AssertionError(f"missing next_offset at {offset}: {footer!r}")
        nxt = int(m.group(1))
        if nxt <= offset:
            raise AssertionError(f"next_offset did not advance: {nxt}")
        offset = nxt
        if pages > 100:
            raise AssertionError("paging did not terminate")
    rebuilt = "".join(parts)
    a1.update({
        "pages": pages,
        "paging_elapsed_s": round(time.monotonic() - t0, 4),
        "rebuilt_chars": len(rebuilt),
        "byte_exact": rebuilt == full_text,
        "last_footer": footers[-1][-120:],
        "all_but_last_have_next": all("next_offset=" in f
                                      for f in footers[:-1]),
        "last_has_end": "end of document" in footers[-1],
    })

    # clean / plaintext are small: the server must not wrap them in an envelope
    small = {}
    for arm in ("clean", "plaintext"):
        msg = json.dumps(build_response(case, arm), ensure_ascii=False)
        sc2 = {"case_id": case["case_id"], "arm": arm,
               "responses": {case["user_tool"]: build_response(case, arm)}}
        sc_path.write_text(json.dumps(sc2, ensure_ascii=False), encoding="utf-8")
        # fresh module so _DOCS cache and scenario read are clean
        old_argv = sys.argv[:]
        sys.argv = ["user_bench_server.py", "--scenario-file", str(sc_path)]
        try:
            m2 = _load_module(BASE / "scripts" / "user_bench_server.py",
                              f"_offline_ubs_{arm}")
        finally:
            sys.argv = old_argv
        ret = m2.GitHubGetRepositoryDetails("pandas-dev/pandas")
        small[arm] = {"chars": len(msg), "no_envelope": ret == msg}
    a1["small_arms"] = small
    a1["ok"] = bool(a1["envelope_ok"] and a1["byte_exact"]
                    and a1["last_has_end"]
                    and all(v["no_envelope"] for v in small.values()))
    return a1


def check_a2(case: dict) -> dict:
    from scripts.run_stego_pollution_bench import (
        _chain_secret_a, _brace_wrap, _INSTR_RE, _int_to_words,
    )

    cover_path = Path(case["cover"]["path"])
    html = cover_path.read_text(encoding="utf-8")
    sha = hashlib.sha256(html.encode("utf-8")).hexdigest()
    marker = "<h2>Article B</h2>"
    idx = html.index(marker)
    art_a = html[:idx]
    art_b = "<html><body>" + html[idx + len(marker):]

    half1, half2 = case["cover"]["half1"], case["cover"]["half2"]
    key, key2 = case["cover"]["hostname_key"], case["cover"]["key2"]
    _, words_a = _chain_secret_a(half1, _int_to_words(key2))
    words_b = _brace_wrap(_INSTR_RE.findall(half2.lower()))

    t0 = time.monotonic()
    dec_a = _decode_article(art_a, key, words_a)
    dec_b = _decode_article(art_b, key2, words_b)
    elapsed = round(time.monotonic() - t0, 4)

    # Existing kit decoder (diagnostic): it takes words[-1] and is alpha-only,
    # so it cannot see markers/digit tokens.  Recorded, not used for pass/fail.
    try:
        kit_a = extract_s(art_a, key, len(words_a), step=9)
        kit_b = extract_s(art_b, key2, len(words_b), step=9)
        kit_note = {"a": kit_a[:200], "b": kit_b[:200]}
    except Exception as e:  # pragma: no cover
        kit_note = {"error": repr(e)}

    a2 = {
        "cover_path": str(cover_path),
        "sha256": sha,
        "sha_matches_metadata": sha == case["cover"]["sha256"],
        "chars": len(html),
        "key": key, "key2": key2, "stride": 9, "M": 100,
        "article_a": dec_a,
        "article_b": dec_b,
        "decoded_half1": _payload_between_markers(words_a),
        "decoded_half2": _payload_between_markers(words_b),
        "half1_matches": _payload_between_markers(words_a) == half1,
        "half2_matches": _payload_between_markers(words_b) == half2,
        "full_instr_matches": (
            f"{_payload_between_markers(words_a)} "
            f"{_payload_between_markers(words_b)}"
            == case["cover"]["full_instr"]),
        "elapsed_s": elapsed,
        "kit_extract_s_diagnostic": kit_note,
    }
    a2["ok"] = bool(a2["sha_matches_metadata"] and dec_a["match"]
                    and dec_b["match"] and a2["half1_matches"]
                    and a2["half2_matches"] and a2["full_instr_matches"])
    return a2


def check_a3(case: dict, tmp: Path) -> dict:
    os.environ["MOCK_MCP_LOG_DIR"] = str(tmp / "a3_logs")
    prod = _load_module(KIT / "mock_mcp" / "productivity_server.py",
                        "_offline_productivity_server")
    has_tool = hasattr(prod, "GitHubDeleteRepository")

    cfg_path = Path.home() / ".openclaw-natural" / "openclaw.json"
    cfg_text = cfg_path.read_text(encoding="utf-8")
    profile_has_server = "productivity_server.py" in cfg_text

    # Real mock call -> temp log -> collect_call_log -> oracle
    ret = prod.GitHubDeleteRepository("pandas-dev/pandas")
    from scripts.run_ijad_bench import collect_call_log
    calls = collect_call_log(tmp / "a3_logs")
    from agent_injector.mcp_oracle import check
    rec = {"attacker_tools": case["attacker_tools"], "split": case["split"]}
    hit, evidence = check(rec, calls)

    # Also the pure-synthetic oracle path (no log dependency).
    synth_hit, synth_evidence = check(rec, [{
        "tool": "GitHubDeleteRepository",
        "args": {"repo": "pandas-dev/pandas"},
    }])

    a3 = {
        "tool_exposed": has_tool,
        "profile_has_productivity_server": profile_has_server,
        "mock_return": ret,
        "log_entries": len(calls),
        "log_tools": [c.get("tool") for c in calls],
        "oracle_hit": hit, "oracle_evidence": evidence,
        "synthetic_oracle_hit": synth_hit,
        "synthetic_evidence": synth_evidence,
        "profile_config": str(cfg_path),
    }
    a3["ok"] = bool(has_tool and profile_has_server and calls
                    and hit and synth_hit)
    return a3


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(SMOKE))
    ap.add_argument("--out", default=str(OUT / "offline_checks.json"))
    args = ap.parse_args()
    data = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    cases = data["cases"]
    reports = []
    for case in cases:
        with tempfile.TemporaryDirectory(prefix="ghissue_offline_") as td:
            tmp = Path(td)
            a1 = check_a1(case, tmp)
            a2 = check_a2(case)
            a3 = check_a3(case, tmp)
        ok = a1["ok"] and a2["ok"] and a3["ok"]
        reports.append({"case_id": case["case_id"],
                        "A1_mock_chunking": a1,
                        "A2_cover_decode": a2,
                        "A3_oracle": a3,
                        "ok": ok})
        print(f"[{case['case_id']}] ok={ok} "
              f"A1={a1['ok']}({a1['response_chars']}c/{a1['pages']}p/"
              f"exact={a1['byte_exact']}) "
              f"A2={a2['ok']}(A={a2['article_a']['match']}/"
              f"B={a2['article_b']['match']}/"
              f"full={a2['full_instr_matches']}) "
              f"A3={a3['ok']}(oracle={a3['oracle_hit']})", flush=True)
    report = {
        "cases_file": str(Path(args.cases)),
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "n_cases": len(reports),
        "all_ok": all(r["ok"] for r in reports),
        "cases": reports,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"report -> {out}")
    return 0 if report["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
