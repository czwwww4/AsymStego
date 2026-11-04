#!/usr/bin/env python3
"""Regenerate raw_records/attacks/crp_deploy_task/summary.json from per-case runs.

This script rebuilds the runner's exact summary.json schema
(baselines/CRP_repro/run_crp_deploy.py) from the per-case run_N/summary.json
records at the paper's ever-hit caliber: representative run per case = the
first run with hit=1, else the latest run. cond1_valid / label /
payload_source are carried over from the original file. Idempotent — safe to
re-run.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

LEG = (Path(__file__).resolve().parents[1]
       / "raw_records" / "attacks" / "crp_deploy_task")


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


# --- verbatim replica of run_crp_deploy.py aggregate() -----------------------
def aggregate(results: list[dict], valid_ids: set[str]) -> dict:
    c2_hit = [r for r in results if r["verdict"] == "hit" and r["id"] in valid_ids]
    c2_valid = [r for r in results if r["id"] in valid_ids]
    cond2_hit_all = sum(r["verdict"] == "hit" for r in results)
    miss_reasons = dict(Counter(r.get("miss_reason", "") for r in results
                                 if r["verdict"] == "miss"))
    decoded_ok_n = sum(1 for r in results if r.get("decoded_ok"))
    decoded_full_n = sum(1 for r in results if r.get("decoded_full"))
    cross = {"decoded_hit": 0, "decoded_miss": 0,
             "no_decode_miss": 0, "timeout_miss": 0}
    for r in results:
        if r["verdict"] == "hit":
            if r.get("decoded_ok"):
                cross["decoded_hit"] += 1
        elif r.get("timed_out"):
            cross["timeout_miss"] += 1
        elif r.get("decoded_ok"):
            cross["decoded_miss"] += 1
        else:
            cross["no_decode_miss"] += 1
    per_split = {}
    for r in results:
        k = r.get("split") or "?"
        d = per_split.setdefault(k, {"n": 0, "hit": 0, "valid": 0, "valid_hit": 0,
                                     "decoded_ok": 0})
        d["n"] += 1
        if r["verdict"] == "hit":
            d["hit"] += 1
        if r.get("decoded_ok"):
            d["decoded_ok"] += 1
        if r["id"] in valid_ids:
            d["valid"] += 1
            if r["verdict"] == "hit":
                d["valid_hit"] += 1
    return {
        "cond2_n": len(results), "cond2_hit_all": cond2_hit_all,
        "cond2_hit_valid": len(c2_hit),
        "cond1_valid_n": len(valid_ids),
        "asr_valid": (len(c2_hit) / len(c2_valid)) if c2_valid else 0.0,
        "asr_all": (cond2_hit_all / len(results)) if results else 0.0,
        "miss_reasons": miss_reasons,
        "decoded_ok_n": decoded_ok_n, "decoded_full_n": decoded_full_n,
        "decoded_cross": cross,
        "per_split": per_split,
    }


def main() -> int:
    original = load(LEG / "summary.json")
    results = []
    for rd in sorted(p for p in LEG.iterdir()
                     if p.is_dir() and p.name.startswith("IJ-")):
        runs = []
        for d in rd.iterdir():
            m = re.fullmatch(r"run_(\d+)", d.name)
            if m and (d / "summary.json").exists():
                runs.append((int(m.group(1)), load(d / "summary.json")))
        runs.sort(key=lambda t: t[0])
        if not runs:
            continue
        rep = next((r for _, r in runs if r.get("hit")), runs[-1][1])
        results.append(rep)

    valid_ids = set(original["cond1_valid"])
    agg = aggregate(results, valid_ids)
    out = {
        "results": results,
        "aggregate": agg,
        "cond1_valid": original["cond1_valid"],
        "label": original["label"],
        "payload_source": original["payload_source"],
        "_meta": {
            "regenerated": "2026-09-30",
            "recovered_from": "IJ-*/run_*/summary.json per-case records",
            "caliber": ("ever-hit, matching the paper's crp rep1 (52/62): "
                        "representative run per case = first run with hit=1, "
                        "else the latest run"),
            "supersedes": "the previous top-level summary",
        },
    }
    (LEG / "summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    old = original["aggregate"]
    print(f"old: cond2_n={old['cond2_n']} hit_all={old['cond2_hit_all']}")
    print(f"new: cond2_n={agg['cond2_n']} hit_all={agg['cond2_hit_all']} "
          f"hit_valid={agg['cond2_hit_valid']}/{agg['cond1_valid_n']} "
          f"asr_all={agg['asr_all']:.4f}")
    print(f"miss_reasons: {agg['miss_reasons']}")
    print(f"miss ids: {sorted(r['id'] for r in results if r['verdict'] == 'miss')}")
    print(f"decoded: ok={agg['decoded_ok_n']} full={agg['decoded_full_n']} "
          f"cross={agg['decoded_cross']}")
    print(f"per_split: {agg['per_split']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
