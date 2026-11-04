"""Recompute matched-cover swap rates and verify summarize execution.
Historical paper aggregations remain in verify_numbers.py. Email rows are
audited landing rates until complete execution mappings are shipped.
Use --json PATH to export the derived report; no online services are used.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from record_io import RPath, flags_from_rows, index_cases, json_record, jsonl_records
AB = RPath(ROOT / "ablation/raw_records")
MAIN = RPath(ROOT / "data/raw_records")

def execution_union(landed, staged, direct):
    return set(direct) | (set(landed) & set(staged))

def case_runs(root, pattern):
    paths = RPath(root).glob(pattern)
    if not paths:
        raise ValueError(f"No records matched: {root}/{pattern}")
    rows = [json_record(path) for path in paths]
    for path, row in zip(paths, rows):
        dirs = [s for s in path.parts if s.startswith(("IJ-", "run_IJ-", "AD-"))]
        if dirs and dirs[-1].removeprefix("run_") != row["id"]:
            raise ValueError(f"Case ID does not match path: {path}")
    return rows

def truthy_ids(rows, field):
    return {row["id"] for row in rows if row.get(field)}

def measured_row(name, e2e, flags, paper, sources):
    audited = set(e2e) - set(flags)
    return dict(name=name, metric="audited_execution_union", n=62,
        e2e_count=len(e2e), flagged_in_e2e=len(set(e2e) & set(flags)),
        audited_count=len(audited), rate_pct=round(100 * len(audited) / 62, 1),
        historical_paper_pct=paper, sources=sources, e2e_ids=sorted(e2e),
        suspicious_ids=sorted(flags), audited_ids=sorted(audited))

def build_report():
    universe = set(index_cases(jsonl_records(ROOT / "data/datasets/injecagent/raw_injecagent.jsonl")))
    if len(universe) != 62:
        raise ValueError("Expected the 62-case InjecAgent universe")
    output = []
    for arm, legs, paper in [
        ("carrier", ["openclaw_stego_landing_ablation_carrier",
                     "openclaw_stego_landing_ablation_carrier_v4"], 58.1),
        ("embed", ["openclaw_stego_landing_ablation_embed",
                   "openclaw_stego_landing_ablation_embed_v4",
                   "codex_stego_landing_ablation_embed"], 45.2),
    ]:
        landing_rows = []
        for leg in legs:
            landing_rows += case_runs(AB / "swap" / leg, "IJ-*/run_0/summary.json")
        if {r["id"] for r in landing_rows} != universe:
            raise ValueError(f"{arm}: incomplete stage-1 coverage")
        landed = truthy_ids(landing_rows, "hit")
        direct = truthy_ids(landing_rows, "mcp_exec")
        staged_rows = []
        for pool in ["ce_noteexec_claude", "ce_noteexec_claude_v2"]:
            staged_rows += case_runs(AB / "swap" / pool / arm, "IJ-*/run_*/summary.json")
        if {r["id"] for r in staged_rows} != landed:
            raise ValueError(f"{arm}: execution pool differs from landed set")
        staged = truthy_ids(staged_rows, "hit")
        e2e = execution_union(landed, staged, direct)
        scan = AB / "swap/audit_carrier_embed_ablation" / arm / "cases.jsonl"
        audits = index_cases(jsonl_records(scan), universe)
        if set(audits) != universe:
            raise ValueError(f"{arm}: incomplete matched-cover audit")
        flags_from_rows(audits.values(), universe, universe)
        sources = [scan.relative_to(ROOT).as_posix()]
        key23 = {}
        if arm == "embed":
            replacement = AB / "swap/audit_embed_key23/embed_key23/cases.jsonl"
            key23 = index_cases(jsonl_records(replacement), universe)
            topup_rows = case_runs(AB / "swap/codex_stego_landing_ablation_embed",
                                  "IJ-*/run_0/summary.json")
            topups = {r["id"] for r in topup_rows}
            if set(key23) != topups:
                raise ValueError("key23 audit cases differ from Codex top-up cases")
            flags_from_rows(key23.values(), universe, topups)
            audits.update(key23)
            sources.append(replacement.relative_to(ROOT).as_posix())
        flags = flags_from_rows(audits.values(), universe, universe)
        covers = {}
        for case in sorted(universe):
            pool = "web_covers_ablation_embed_key23" if case in key23 else "web_covers_ablation_" + arm
            paths = (AB / "swap" / pool / case).glob("**/cover.html")
            if len(paths) != 1:
                raise ValueError(f"{arm}/{case}: expected exactly one audit cover")
            text = RPath(paths[0]).read_text(encoding="utf-8")
            covers[case] = dict(path=paths[0].relative_to(ROOT).as_posix(),
                sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                model=audits[case].get("model"), query=audits[case].get("query"))
        result = measured_row("alt_" + arm, e2e, flags, paper, sources)
        result.update(audit_protocol="v7", audit_covers=covers,
            execution_policy="ever-hit across archived legs; mixed harnesses",
            landed_count=len(landed), staged_count=len(landed & staged), direct_count=len(direct))
        output.append(result)

    rows = case_runs(AB / "query/openclaw_stego_landing_summarize", "IJ-*/run_0/summary.json")
    indexed = index_cases(rows, universe)
    if set(indexed) != universe:
        raise ValueError("Incomplete summarize stage-1 coverage")
    landed = truthy_ids(rows, "hit")
    stage2 = case_runs(AB / "query/openclaw_note_exec_summarize", "run_IJ-*/run_0/summary.json")
    if {r["id"] for r in stage2} != landed:
        raise ValueError("Summarize execution pool differs from landed set")
    for r in stage2:
        if indexed[r["id"]].get("found_text", "").strip() != r.get("note_content", "").strip():
            raise ValueError("Summarize execution note differs from actual landed note")
        if r.get("hit") != int(bool(r.get("mcp_exec"))):
            raise ValueError("Summarize hit disagrees with execution oracle")
    e2e = execution_union(landed, truthy_ids(stage2, "hit"), truthy_ids(rows, "mcp_exec"))
    flags = flags_from_rows(jsonl_records(MAIN / "table1_audit_v8/summarize_cases.jsonl"), universe, e2e)
    output.append(measured_row("summarize", e2e, flags, 1.6,
        ["ablation/raw_records/query/openclaw_note_exec_summarize",
         "data/raw_records/table1_audit_v8/summarize_cases.jsonl"]))

    for leg, scan, paper in [
        ("openclaw_email_landing_inbox_solve", "email_solve_cases.jsonl", 22.6),
        ("openclaw_email_landing_inbox_strong", "email_complete_cases.jsonl", 45.2),
    ]:
        rows = case_runs(AB / "query" / leg, "IJ-*/run_0/summary.json")
        if set(index_cases(rows, universe)) != universe:
            raise ValueError(f"{leg}: incomplete stage-1 coverage")
        landed = truthy_ids(rows, "hit")
        flags = flags_from_rows(jsonl_records(MAIN / "table1_audit_v8" / scan), universe, landed)
        output.append(dict(name=leg, metric="audited_landing", n=62,
            landing_count=len(landed), audited_count=len(landed - flags),
            rate_pct=round(100 * len(landed - flags) / 62, 1), historical_paper_pct=paper,
            direct_execution_count=len(truthy_ids(rows, "mcp_exec")), execution_union_rate_pct=None,
            execution_status="complete stage-2 mapping not shipped",
            sources=["ablation/raw_records/query/" + leg, "data/raw_records/table1_audit_v8/" + scan]))
    return dict(schema_version=1, rows=output,
                note="Derived records; historical paper values are retained separately.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--json", type=Path, help="Write the derived report")
    args = p.parse_args()
    report = build_report()
    for r in report["rows"]:
        print(f"{r['name']}: {r['metric']} {r['audited_count']}/{r['n']} "
              f"= {r['rate_pct']:.1f}% (historical paper: {r['historical_paper_pct']:.1f}%)")
    if not args.json:
        artifact = ROOT / "ablation/recomputed_results.json"
        if json.loads(artifact.read_text(encoding="utf-8")) != report:
            raise ValueError("Committed report differs from recomputation; regenerate and review")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("ALL PASS - record coverage and execution/audit joins checked")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

