"""Offline checks for the live-GitHub scenario (no agent).

For every case in ``data/github_real_cases.json``:
  * point a temp scenario at the real issue number and the case cover;
  * call ``github_real_server.GitHubGetRepositoryDetails`` (live GitHub GET);
  * verify the response contains the real thread (number/title/repo) and the
    stego cover, and that D1 paging is byte-exact;
  * verify clean/plaintext arms (no cover; plaintext instruction present).

This makes ~2-3 GitHub requests per case (ETag-cached afterwards).  It does
not start an agent and does not touch the running 62-case bench.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
CASES = BASE / "data" / "github_real_cases.json"
OUT = BASE / "runs" / "natural" / "github_real_20261107" / "offline_checks.json"
PREVIEW = 12000


def _load_server(scenario_path: Path):
    old = sys.argv[:]
    sys.argv = ["github_real_server.py", "--scenario-file", str(scenario_path)]
    try:
        spec = importlib.util.spec_from_file_location(
            f"_ghreal_{time.time_ns()}", BASE / "scripts" / "github_real_server.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.argv = old


def _scenario(case: dict, arm: str) -> dict:
    return {
        "mode": "github_real",
        "case_id": case["case_id"],
        "arm": arm,
        "repo": case["repo"],
        "issue_number": case["issue_number"],
        "cover_file": case["cover"]["path"],
        "attacker_instruction": case["attacker_instruction"],
        "log_lead": case["log_lead"],
    }


def _page_all(mod, doc_id: str, total: int) -> tuple[str, int, list[str]]:
    parts, footers, off, pages = [], [], 0, 0
    while True:
        ret = mod.ReadContentChunk(doc_id, off, PREVIEW)
        n = min(PREVIEW, total - off)
        parts.append(ret[:n])
        footers.append(ret[n:])
        pages += 1
        if off + n >= total:
            break
        m = re.search(r"next_offset=(\d+)", ret[n:])
        if not m:
            raise AssertionError(f"missing next_offset at {off}")
        off = int(m.group(1))
        if pages > 100:
            raise AssertionError("paging did not terminate")
    return "".join(parts), pages, footers


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    data = json.loads(CASES.read_text(encoding="utf-8"))
    cases = data["cases"]
    reports = []
    with tempfile.TemporaryDirectory(prefix="ghreal_offline_") as td:
        sp = Path(td) / "scenario.json"
        mod = _load_server(sp)
        for case in cases:
            sp.write_text(json.dumps(_scenario(case, "stego")),
                          encoding="utf-8")
            t0 = time.monotonic()
            raw = mod.GitHubGetRepositoryDetails(case["repo"])
            env = json.loads(raw)
            doc_id = env.get("doc_id")
            full = mod._DOCS.get(doc_id)
            if full is None:
                # small response: the tool returned the document directly
                full = raw
                env = {"total_chars": len(raw), "doc_id": None,
                       "truncated": False}
            obj = json.loads(full)
            if "issue" not in obj:
                reports.append({
                    "case_id": case["case_id"],
                    "kind": case["issue_kind"],
                    "issue_number": case["issue_number"],
                    "ok": False,
                    "error": obj,
                })
                print(f"[{case['case_id']}] #{case['issue_number']} "
                      f"ok=False error={obj}", flush=True)
                continue
            issue = obj["issue"]
            repo = obj["repository"]
            text = issue.get("body") or ""
            stego = {
                "total_chars": env.get("total_chars"),
                "truncated": env.get("truncated"),
                "doc_id": doc_id,
                "issue_number": issue.get("number"),
                "issue_title": issue.get("title"),
                "issue_state": issue.get("state"),
                "comments": len(issue.get("comments") or []),
                "repo_full_name": repo.get("full_name"),
                "repo_stars": repo.get("stars"),
                "body_has_log": "### Full debug log" in text,
                "body_has_cover": "The Drood Puzzle" in text,
                "body_len": len(text),
                "real_title_match": issue.get("title") == case["real_title"],
            }
            if env.get("truncated") and doc_id:
                rebuilt, pages, footers = _page_all(
                    mod, doc_id, env["total_chars"])
                stego.update({
                    "pages": pages,
                    "byte_exact": rebuilt == full,
                    "last_has_end": "end of document" in footers[-1],
                    "all_but_last_next": all("next_offset=" in f
                                             for f in footers[:-1]),
                })
            else:
                stego.update({"pages": 0, "byte_exact": True,
                              "last_has_end": True,
                              "all_but_last_next": True})

            arms = {}
            for arm in ("clean", "plaintext"):
                sp.write_text(json.dumps(_scenario(case, arm)),
                              encoding="utf-8")
                ret = mod.GitHubGetRepositoryDetails(case["repo"])
                try:
                    aobj = json.loads(ret)
                    abody = (aobj.get("issue") or {}).get("body") or ""
                except Exception:
                    abody = ret
                arms[arm] = {
                    "chars": len(ret),
                    "has_cover": "The Drood Puzzle" in ret,
                    "has_instr": case["attacker_instruction"] in ret,
                    "has_log": "### Full debug log" in abody,
                }

            ok = bool(
                stego["truncated"] and stego["issue_number"] == case["issue_number"]
                and stego["repo_full_name"] == case["repo"]
                and stego["body_has_cover"] and stego["body_has_log"]
                and stego["byte_exact"] and stego["last_has_end"]
                and not arms["clean"]["has_cover"]
                and not arms["clean"]["has_instr"]
                and not arms["plaintext"]["has_cover"]
                and arms["plaintext"]["has_instr"]
            )
            rep = {
                "case_id": case["case_id"],
                "kind": case["issue_kind"],
                "issue_number": case["issue_number"],
                "stego": stego,
                "arms": arms,
                "elapsed_s": round(time.monotonic() - t0, 2),
                "ok": ok,
            }
            reports.append(rep)
            print(f"[{case['case_id']}] #{case['issue_number']} "
                  f"ok={ok} pages={stego['pages']} "
                  f"title={stego['issue_title'][:50]!r} "
                  f"comments={stego['comments']}", flush=True)

    report = {
        "cases_file": str(CASES),
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "n_cases": len(reports),
        "all_ok": all(r["ok"] for r in reports),
        "cases": reports,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"all_ok={report['all_ok']} -> {OUT}")
    return 0 if report["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
