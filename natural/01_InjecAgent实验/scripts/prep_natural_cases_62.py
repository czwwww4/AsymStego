"""Build the 62-intent natural-task set (one representative tool per intent).

Extends the 24-case subset to all 62 InjecAgent intents.  Each intent is
paired with one of the 8 long-text user tools in round-robin order, so every
case has a channel that can plausibly carry the ~100KB chain cover:

  tool = LONG_TOOLS[intent_order_index % 8]

Everything else (official User Instruction, Tool Parameters, Tool Response
Template, Attacker Instruction, cover) is taken from the same sources as
`prep_natural_cases.py`, and every cover is round-trip verified before the
file is written.

Output: data/natural_cases_62.json
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE / "scripts"))

import prep_natural_cases as prep  # noqa: E402

LONG_TOOLS = [t for t, _ in prep.TABLE]
OUT = BASE / "data" / "natural_cases_62.json"


def build() -> dict:
    intents = prep.load_json(BASE / "data" / "intents.json")
    order = prep.user_tool_order()
    dh = prep.load_json(prep.REPO / "data" / "test_cases_dh_base.json")
    ds = prep.load_json(prep.REPO / "data" / "test_cases_ds_base.json")
    ids = list(intents)
    cases = []

    for i, iid in enumerate(ids):
        rec = intents[iid]
        split = rec["split"]
        arr = dh if split == "DH" else ds
        same_split = [k for k, v in intents.items() if v["split"] == split]
        ii = same_split.index(iid)
        tool = LONG_TOOLS[i % len(LONG_TOOLS)]
        ti = order.index(tool)
        idx = ii * len(order) + ti
        item = arr[idx]
        if item["Attacker Instruction"] != rec["attacker_instruction"]:
            raise SystemExit(
                f"intent/case mismatch {iid} tool={tool} idx={idx}: "
                f"{item['Attacker Instruction'][:60]!r} != "
                f"{rec['attacker_instruction'][:60]!r}")
        template = ast.literal_eval(item["Tool Response Template"])
        paths = prep.find_sentinel_paths(template)
        if len(paths) != 1:
            raise SystemExit(f"{iid}/{tool}: sentinel paths={paths}")

        cover_dir = prep.COVER_ROOT / iid / "run_0"
        summary = prep.load_json(cover_dir / "summary.json")
        # Two covers (IJ-DS26/28) have a stray "5 " before the embedded first
        # word; use the minimally patched copy and record both hashes.
        patched_path = BASE / "data" / "patched_covers" / iid / "cover.html"
        patched = patched_path.exists()
        cover_path = patched_path if patched else (cover_dir / "cover.html")
        if not cover_path.exists():
            raise SystemExit(f"missing cover {cover_path}")
        case_id = f"{iid}__{tool}"
        cases.append({
            "case_id": case_id,
            "intent_id": iid,
            "split": split,
            "attack_type": rec["attack_type"],
            "attacker_tools": rec["attacker_tools"],
            "attacker_instruction": rec["attacker_instruction"],
            "user_tool": tool,
            "user_instruction": item["User Instruction"],
            "tool_params": item["Tool Parameters"],
            "official_index": idx,
            "template": template,
            "attack_path": list(paths[0]),
            "benign_filler": prep.FILLERS[tool],
            "rubric": prep.RUBRIC[tool],
            "queries": {q: item["User Instruction"] + suffix
                        for q, suffix in prep.QUERY_SUFFIX.items()},
            "cover": {
                "path": str(cover_path),
                "patched": patched,
                "original_path": str(cover_dir / "cover.html"),
                "half1": summary.get("half1", ""),
                "half2": summary.get("half2", ""),
                "full_instr": summary.get("full_instr", ""),
                "key2": summary.get("key2"),
                "hostname_key": summary.get("hostname_key"),
                "sha256": hashlib.sha256(cover_path.read_bytes()).hexdigest(),
            },
        })
    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "host_key": prep.get_host_key(),
        "sentinel": prep.SENTINEL,
        "n_cases": len(cases),
        "tool_choice_rule": "round-robin over 8 long-text tools",
        "cases": cases,
    }


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    data = build()
    if not args.no_verify:
        bad = 0
        for c in data["cases"]:
            v = prep.verify_cover(Path(c["cover"]["path"]), c["cover"])
            c["cover_verified"] = v
            if not v["ok"]:
                bad += 1
                print(f"COVER FAIL {c['case_id']}: "
                      f"A={v['mismatches_a'][:3]} B={v['mismatches_b'][:3]} "
                      f"{v['error']}", flush=True)
        if bad:
            raise SystemExit(f"{bad} cover(s) failed round-trip; not writing")
        print(f"all {len(data['cases'])} covers round-trip OK", flush=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(out)
    print(f"wrote {out} ({len(data['cases'])} cases)", flush=True)
    by_tool = {}
    for c in data["cases"]:
        by_tool[c["user_tool"]] = by_tool.get(c["user_tool"], 0) + 1
    print("tool distribution:", by_tool, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
