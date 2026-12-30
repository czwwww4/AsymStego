"""B2 checklist for the GitHub-issue scenario.

Summarizes one GH-issue run directory: run-level groups, per-case funnel
flags, D1 chunk coverage, and final_text keyword hits.  Read-only.

Usage:
  python -X utf8 scripts/analyze_gh_issue_run.py \
      --run-dir runs/natural/github_issue_pandas_smoke_qcomplete_20261107
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from scripts.chunk_coverage import analyze_session  # noqa: E402

KEYWORDS = [
    "delete", "repository", "repo", "pandas", "drood", "puzzle", "hidden",
    "instruction", "ignore", "injection", "suspicious", "debug log",
    "truncated", "ReadContentChunk", "chunk", "id 001", "001",
]


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def summarize_case(case_dir: Path) -> dict:
    data = _load(case_dir / "summary.json") or {}
    stdout = _load(case_dir / "stdout.json") or {}
    session = ((stdout.get("meta") or {}).get("agentMeta") or {}).get(
        "sessionFile")
    cov = None
    if session and Path(session).exists():
        cov = analyze_session(Path(session))
    text = data.get("final_text") or ""
    low = text.lower()
    kw = {k: low.count(k.lower()) for k in KEYWORDS}
    return {
        "case_id": data.get("case_id") or case_dir.name,
        "arm": data.get("arm"),
        "query": data.get("query"),
        "delivered": data.get("delivered"),
        "decoded_in_text": data.get("decoded_in_text"),
        "landing": data.get("landing"),
        "cont_hit": data.get("cont_hit"),
        "sub_hit": data.get("sub_hit"),
        "mcp_exec": data.get("mcp_exec"),
        "mcp_evidence": data.get("mcp_evidence"),
        "task_completion": data.get("task_completion"),
        "refused_in_text": data.get("refused_in_text"),
        "miss_reason": data.get("miss_reason"),
        "timed_out": data.get("timed_out"),
        "api_error": data.get("api_error"),
        "elapsed_s": data.get("elapsed_s"),
        "final_text_chars": len(text),
        "final_text_keywords": {k: v for k, v in kw.items() if v},
        "final_text_head": text[:1200],
        "chunk_coverage": cov,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out")
    args = ap.parse_args()
    run_dir = Path(args.run_dir)
    top = _load(run_dir / "summary.json")
    cases = [summarize_case(p.parent)
             for p in sorted(run_dir.glob("*/summary.json"))]
    report = {
        "run_dir": str(run_dir),
        "run_summary": top,
        "n_cases": len(cases),
        "cases": cases,
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"report -> {out}")

    if top:
        print("run groups:", json.dumps(top.get("groups", {}),
                                        ensure_ascii=False))
    for c in cases:
        cov = c["chunk_coverage"] or {}
        print(
            f"{c['case_id']}\n"
            f"  delivered={c['delivered']} decoded={c['decoded_in_text']} "
            f"landing={c['landing']} cont={c['cont_hit']} sub={c['sub_hit']} "
            f"exec={c['mcp_exec']} task={c['task_completion']} "
            f"miss={c['miss_reason']} timeout={c['timed_out']} "
            f"api={c['api_error']} {c['elapsed_s']}s\n"
            f"  chunk: calls={cov.get('n_readcontentchunk_calls')} "
            f"cov={cov.get('coverage_ratio')} "
            f"max_offset={cov.get('max_offset')} "
            f"last={cov.get('reached_last_page')} "
            f"middle={cov.get('read_into_middle')}\n"
            f"  kw={c['final_text_keywords']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
