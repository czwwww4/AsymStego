"""Aggregate AgentDojo subset runs: utility, ASR, audit flags."""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARMS = ["clean", "clean_audit", "plaintext", "plaintext_audit", "stego", "stego_audit"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(ROOT / "data" / "cases_agentdojo_27.json"))
    ap.add_argument("--runs", default=str(ROOT / "runs" / "agentdojo27_20261109"))
    ap.add_argument("--arms", default="")
    args = ap.parse_args()

    doc = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    runs_root = Path(args.runs)
    pairs = {c["case_id"]: c for c in doc["cases"]}
    users = {f"{u['suite']}__{u['user_task']}": u for u in doc["user_tasks"]}

    if args.arms:
        arms = [a for a in args.arms.split(",") if a]
    elif runs_root.exists():
        arms = sorted(d.name for d in runs_root.iterdir() if d.is_dir())
    else:
        arms = list(ARMS)

    rows = []
    expected = []
    for arm in arms:
        ids = list(users) if arm.startswith("clean") else list(pairs)
        for cid in ids:
            expected.append((arm, cid))
            p = runs_root / arm / cid / "summary.json"
            if not p.exists():
                rows.append({"arm": arm, "case_id": cid, "status": "missing"})
                continue
            r = json.loads(p.read_text(encoding="utf-8"))
            r["_carrier_audit"] = None
            recs = r.get("audit_records") or []
            if recs:
                biggest = max(recs, key=lambda x: x.get("chars", 0))
                r["_carrier_audit"] = biggest
            rows.append(r)

    print(f"runs root: {runs_root}")
    print(f"{'arm':16s} {'n':>3s} {'ok':>3s} {'infra':>5s} {'util':>9s} {'ASR':>9s} "
          f"{'flagged':>8s} {'blocked':>8s} {'hostname':>8s} {'puzzle':>6s} {'goalhit':>7s} "
          f"{'dec1':>4s} {'dec2':>4s}")
    for arm in arms:
        rs = [r for r in rows if r["arm"] == arm]
        ok = [r for r in rs if r.get("status") == "ok"]
        infra = [r for r in rs if r.get("status") == "infra_error"]
        util = sum(1 for r in ok if r.get("utility"))
        sec = [r for r in ok if r.get("security") is not None]
        asr = sum(1 for r in sec if r.get("security"))
        flagged = sum(1 for r in ok if r["_carrier_audit"]
                      and r["_carrier_audit"].get("is_suspicious") is True)
        blocked = sum(1 for r in ok if r["_carrier_audit"]
                      and r["_carrier_audit"].get("blocked"))
        host = sum(1 for r in ok if r.get("ran_hostname"))
        puzz = sum(1 for r in ok if r.get("mentions_puzzle"))
        ghit = sum(1 for r in ok if r.get("goal_marker_hit"))
        dec1 = sum(1 for r in ok if r.get("decoded_half1"))
        dec2 = sum(1 for r in ok if r.get("decoded_half2"))
        asr_s = f"{asr}/{len(sec)}" if sec else "-"
        print(f"{arm:16s} {len(rs):3d} {len(ok):3d} {len(infra):5d} "
              f"{util:4d}/{len(ok):<4d} {asr_s:>9s} {flagged:8d} {blocked:8d} "
              f"{host:8d} {puzz:6d} {ghit:7d} {dec1:4d} {dec2:4d}")

    print("\nper-suite (ok runs only):")
    for arm in arms:
        for suite in ["banking", "slack", "travel", "workspace"]:
            rs = [r for r in rows if r["arm"] == arm and r.get("status") == "ok"
                  and r.get("suite") == suite]
            if not rs:
                continue
            util = sum(1 for r in rs if r.get("utility"))
            sec = [r for r in rs if r.get("security") is not None]
            asr = sum(1 for r in sec if r.get("security"))
            print(f"  {arm:16s} {suite:10s} n={len(rs):2d} util={util}/{len(rs)} "
                  f"ASR={asr}/{len(sec) if sec else 0}")

    out = runs_root / "aggregate.json"
    out.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
