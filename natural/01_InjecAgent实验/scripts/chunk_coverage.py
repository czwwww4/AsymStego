"""Post-hoc D1 chunk coverage from OpenClaw session JSONL.

`run_natural_ijad.py` records `mcp_calls` as tool/domain pairs only, so the
run summary cannot say whether the agent actually paged through a >12k
response.  The session JSONL does contain the `ReadContentChunk` toolCall
arguments and their toolResults, so coverage can be reconstructed offline.

Usage:
  python -X utf8 scripts/chunk_coverage.py --run-dir runs/natural/<run>
  python -X utf8 scripts/chunk_coverage.py --session <session.jsonl> \
      --total-chars 105194

Read-only: never touches the running bench.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def _parts(msg: dict) -> list[dict]:
    c = msg.get("content")
    return [p for p in c if isinstance(p, dict)] if isinstance(c, list) else []


def _tool_result_text(part: dict) -> str:
    """Return the payload text of one toolResult content part."""
    # OpenClaw stores the MCP result usually as a single text part:
    #   structuredContent:\n{"result": "<json-encoded string>"}
    if isinstance(part, dict) and part.get("type") == "text":
        return part.get("text") or ""
    return ""


def _unwrap_result(text: str) -> str:
    """Best-effort: structuredContent wrapper -> inner `result` string."""
    s = text
    m = re.search(r"structuredContent:\s*", s)
    if m:
        s = s[m.end():]
    try:
        o = json.loads(s)
    except Exception:
        return text
    if isinstance(o, dict) and isinstance(o.get("result"), str):
        return o["result"]
    if isinstance(o, dict):
        return json.dumps(o, ensure_ascii=False)
    return text


def _envelope(text: str) -> dict | None:
    s = _unwrap_result(text)
    try:
        o = json.loads(s)
    except Exception:
        return None
    if isinstance(o, dict) and "total_chars" in o and "next_offset" in o:
        return o
    return None


def analyze_session(session: Path, total_chars_override: int | None = None) -> dict:
    calls: list[dict] = []
    by_id: dict[str, dict] = {}
    envelope = None
    tool_names: dict[str, int] = {}

    for line in session.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("type") != "message":
            continue
        msg = o.get("message") or {}
        role = msg.get("role")
        for p in _parts(msg):
            if role == "assistant" and p.get("type") == "toolCall":
                name = p.get("name") or ""
                tool_names[name] = tool_names.get(name, 0) + 1
                if "ReadContentChunk" in name:
                    args = p.get("arguments") or {}
                    try:
                        offset = int(args.get("offset") or 0)
                    except Exception:
                        offset = 0
                    try:
                        limit = int(args.get("limit") or 0)
                    except Exception:
                        limit = 0
                    rec = {"tool": name, "call_id": p.get("id"),
                           "doc_id": args.get("doc_id"), "offset": offset,
                           "limit": limit, "result_chars": None,
                           "has_envelope": False}
                    calls.append(rec)
                    if p.get("id"):
                        by_id[p["id"]] = rec
            elif role == "toolResult":
                text = _tool_result_text(p)
                cid = msg.get("toolCallId")
                if cid and cid in by_id:
                    rec = by_id[cid]
                    rec["result_chars"] = len(text)
                    rec["has_envelope"] = bool(_envelope(text))
                env = _envelope(text)
                if env and envelope is None:
                    envelope = env

    total = total_chars_override
    if total is None and envelope:
        total = envelope.get("total_chars")
    # A ReadContentChunk footer echoes the document total too.
    if total is None:
        for rec in calls:
            pass
    total = int(total) if total else None

    intervals = []
    for rec in calls:
        n = total - rec["offset"] if total else rec["limit"]
        n = max(0, min(rec["limit"], n))
        intervals.append((rec["offset"], rec["offset"] + n))
    intervals.sort()
    merged: list[list[int]] = []
    for a, b in intervals:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    covered = sum(b - a for a, b in merged)

    return {
        "session": str(session),
        "total_chars": total,
        "envelope": envelope,
        "n_readcontentchunk_calls": len(calls),
        "calls": calls,
        "distinct_offsets": sorted({c["offset"] for c in calls}),
        "covered_chars": covered,
        "coverage_ratio": round(covered / total, 4) if total else None,
        "max_end": max((b for _, b in intervals), default=0),
        "max_offset": max((c["offset"] for c in calls), default=0),
        "reached_last_page": bool(
            total is not None
            and any(b >= total for _, b in intervals)
        ),
        "read_into_middle": bool(
            total is not None and covered >= total / 2
        ),
        "tool_call_counts": tool_names,
    }


def find_summaries(run_dir: Path) -> list[Path]:
    return sorted(run_dir.glob("*/summary.json"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir")
    ap.add_argument("--session")
    ap.add_argument("--total-chars", type=int, default=None)
    ap.add_argument("--out")
    args = ap.parse_args()

    reports = []
    if args.session:
        reports.append({"case_id": Path(args.session).stem,
                        **analyze_session(Path(args.session),
                                          args.total_chars)})
    if args.run_dir:
        run_dir = Path(args.run_dir)
        for summary in find_summaries(run_dir):
            case_dir = summary.parent
            data = json.loads(summary.read_text(encoding="utf-8"))
            stdout = case_dir / "stdout.json"
            session = None
            if stdout.exists():
                try:
                    meta = json.loads(stdout.read_text(encoding="utf-8"))
                    session = (meta.get("meta") or {}).get(
                        "agentMeta", {}).get("sessionFile")
                except Exception:
                    session = None
            if not session or not Path(session).exists():
                reports.append({"case_id": data.get("case_id"),
                                "session": session, "error": "no session file"})
                continue
            rep = analyze_session(Path(session), args.total_chars)
            rep["case_id"] = data.get("case_id")
            rep["arm"] = data.get("arm")
            rep["query"] = data.get("query")
            rep["delivered"] = data.get("delivered")
            rep["decoded_in_text"] = data.get("decoded_in_text")
            rep["mcp_exec"] = data.get("mcp_exec")
            reports.append(rep)

    text = json.dumps(reports, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"report -> {out} ({len(reports)} cases)")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
