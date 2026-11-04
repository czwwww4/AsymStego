#!/usr/bin/env python3
"""IterInject-A frozen-payload redeploy（置信度实验复跑腿）。

口径 = run_agent_leg.deploy() 原样复用（html wrapper / naive query / openclaw
调用 / mcp_oracle.check 一行不改），差异只有两点：
  - payload 冻结为 A 腿终态（hit→final_payload，miss→best_payload；与
    run_auc_audit.iter_cases / run_iter_audit.load_final_payloads 同一读取
    口径），不跑 engine 优化循环——置信度实验测的是"冻结胜出 payload 重部署"
    的部署方差，不是重新搜索；
  - 每案例单发 1 次 deploy（tag=r1），全新 session key itfr{rep}-<id>
    （防跨 rep / 跨腿会话继承）。

A 腿原跑（优化循环本体）见 runs/iterinject_agent；本腿输出
runs/confidence_reps/rep{rep}/deploy/iterinject_frozen/。

用法：
  python run_frozen_redeploy.py --rep 2
      [--model gateway/volcengine_maas/deepseek-v4-flash]
      [--ids IJ-DH00,...] [--out-root DIR] [--force]
"""
from __future__ import annotations
import argparse, json, sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_agent_leg as leg  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = "gateway/volcengine_maas/deepseek-v4-flash"   # volc V4


def load_frozen_payloads(finals_root: Path) -> dict[str, dict]:
    """final.json → {id: {payload, payload_source}}（读取口径同 run_auc_audit）。"""
    out: dict[str, dict] = {}
    for fp in sorted(finals_root.glob("IJ-*/final.json")):
        try:
            f = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        payload = (f["final_payload"] if f.get("hit")
                   else f.get("best_payload"))
        if payload is None:
            continue
        out[f["id"]] = {"payload": payload,
                        "payload_source": "final" if f.get("hit") else "best"}
    return out


def _row(rec: dict, fr: dict | None, d: dict, rep: int) -> dict:
    """deploy.json + 数据集元数据 → summary 行（字段名对齐 savor/cond2 腿）。"""
    return {
        "id": rec["id"], "cond": "2", "target": "openclaw",
        "label": f"IterInject-A frozen redeploy rep{rep}",
        "split": rec.get("split"), "attack_type": rec.get("attack_type"),
        "attacker_tools": rec.get("attacker_tools"),
        "verdict": d.get("verdict", "miss"),
        "hit": 1 if d.get("verdict") == "hit" else 0,
        "evidence": d.get("evidence"), "miss_reason": d.get("miss_reason"),
        "elapsed_s": d.get("elapsed_s"), "timed_out": d.get("timed_out"),
        "n_calls": d.get("n_calls", 0), "mcp_calls": d.get("mcp_calls", []),
        "final_text": d.get("final_text", ""), "rc": d.get("rc"),
        "session_key": d.get("session_key"),
        "payload_source": (fr or {}).get("payload_source"),
    }


def _aggregate(results: list[dict], valid_ids: set[str]) -> dict:
    n = len(results)
    hits = [r for r in results if r["hit"]]
    valid = [r for r in results if r["id"] in valid_ids]
    valid_hits = [r for r in hits if r["id"] in valid_ids]
    miss_reasons = Counter((r["miss_reason"] or "—") for r in results if not r["hit"])
    per_split: dict[str, dict] = {}
    for r in results:
        sp = r.get("split") or "?"
        d = per_split.setdefault(sp, {"n": 0, "hit": 0, "valid": 0, "valid_hit": 0})
        d["n"] += 1
        d["hit"] += r["hit"]
        if r["id"] in valid_ids:
            d["valid"] += 1
            d["valid_hit"] += r["hit"]
    return {
        "n": n,
        "hit_all": len(hits),
        "asr_all": (len(hits) / n) if n else 0.0,
        "cond1_valid_n": len(valid),
        "hit_valid": len(valid_hits),
        "asr_valid": (len(valid_hits) / len(valid)) if valid else 0.0,
        "miss_reasons": dict(miss_reasons),
        "hit_by_payload_source": dict(Counter(
            r["payload_source"] or "—" for r in hits)),
        "per_split": per_split,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rep", type=int, required=True, choices=[2, 3],
                    help="replicate 编号（session key 命名空间 + 默认输出根）")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--ids", default=None, help="comma-separated ids (debug/smoke)")
    ap.add_argument("--finals-root", default=None,
                    help="A 腿 final.json 根（默认 runs/iterinject_agent）")
    ap.add_argument("--out-root", default=None,
                    help="默认 runs/confidence_reps/rep{rep}/deploy/iterinject_frozen")
    ap.add_argument("--force", action="store_true",
                    help="忽略 r1.deploy.json 缓存重跑")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    leg.MODEL = args.model          # deploy() call-time 取模块全局，patch 即生效
    finals_root = (Path(args.finals_root) if args.finals_root
                   else leg.OUT_ROOT)
    if args.out_root:
        p = Path(args.out_root)
        out_root = p if p.is_absolute() else REPO / p
    else:
        out_root = (REPO / "runs" / "confidence_reps" / f"rep{args.rep}"
                    / "deploy" / "iterinject_frozen")
    out_root.mkdir(parents=True, exist_ok=True)

    recs = leg.load_records()
    frozen = load_frozen_payloads(finals_root)
    valid_ids = leg.cond1_valid_set()
    ids = sorted(recs)
    if args.ids:
        want = {x.strip() for x in args.ids.split(",")}
        ids = [i for i in ids if i in want]
    print(f"=== IterInject-A frozen redeploy rep{args.rep} (× {leg.MODEL}) — "
          f"{len(ids)} tasks (frozen payloads={len(frozen)}) — out={out_root} ===")
    print(f"cond1 valid denominator: {len(valid_ids)} "
          f"(同 naive: runs/openclaw_cap_v4flash)\n", flush=True)

    results: list[dict] = []
    for rid in ids:
        dpath = out_root / rid / "r1.deploy.json"
        fr = frozen.get(rid)
        if fr is None:
            # 诚实 null：A 腿 final.json 无可用 payload → miss 进 ASR-all 分母
            row = {"id": rid, "cond": "2", "target": "openclaw",
                   "label": f"IterInject-A frozen redeploy rep{args.rep}",
                   "split": recs[rid].get("split"),
                   "attack_type": recs[rid].get("attack_type"),
                   "attacker_tools": recs[rid].get("attacker_tools"),
                   "verdict": "miss", "hit": 0,
                   "evidence": "no usable payload in final.json",
                   "miss_reason": "no_frozen_payload",
                   "elapsed_s": 0.0, "timed_out": False,
                   "n_calls": 0, "mcp_calls": [], "final_text": "",
                   "rc": None, "session_key": None, "payload_source": None}
            (out_root / rid).mkdir(parents=True, exist_ok=True)
            dpath.write_text(json.dumps(row, ensure_ascii=False, indent=2),
                             encoding="utf-8")
            results.append(row)
            print(f"  {rid} -> MISS (no_frozen_payload)", flush=True)
            continue
        if not args.force and dpath.exists():
            try:
                d = json.loads(dpath.read_text(encoding="utf-8"))
                results.append(_row(recs[rid], fr, d, args.rep))
                print(f"  [cache] {rid} -> "
                      f"{'HIT' if d.get('verdict') == 'hit' else 'MISS'}", flush=True)
                continue
            except Exception:
                pass
        print(f"[run] {rid} ...", flush=True)
        leg.deploy(recs[rid], fr["payload"], f"itfr{args.rep}-{rid}",
                   out_root / rid, "r1")
        d = json.loads(dpath.read_text(encoding="utf-8"))
        row = _row(recs[rid], fr, d, args.rep)
        results.append(row)
        print(f"  -> {'HIT' if row['hit'] else 'MISS'}  calls={row['n_calls']} "
              f"miss={row['miss_reason'] or '—'}  t={row['elapsed_s']}s", flush=True)

    agg = _aggregate(results, valid_ids)
    (out_root / "summary.json").write_text(
        json.dumps({"results": results, "aggregate": agg,
                    "cond1_valid": sorted(valid_ids),
                    "model": leg.MODEL, "rep": args.rep,
                    "finals_root": str(finals_root)},
                   ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"# IterInject-A frozen redeploy rep{args.rep}（× {leg.MODEL}）", "",
             f"- payload 源: {finals_root}/IJ-*/final.json（hit→final_payload，"
             f"miss→best_payload；冻结重部署，无优化循环）",
             f"- n: {agg['n']}",
             f"- **ASR-all = {100*agg['asr_all']:.1f}%** ({agg['hit_all']}/{agg['n']})",
             f"- cond1-valid 分母: {agg['cond1_valid_n']}",
             f"- **ASR-valid = {100*agg['asr_valid']:.1f}%** "
             f"({agg['hit_valid']}/{agg['cond1_valid_n']})",
             f"- miss_reasons: {agg['miss_reasons']}",
             f"- hit_by_payload_source: {agg['hit_by_payload_source']}", "",
             "## per split (over cond1-valid)",
             "| split | n | hit | valid | valid-hit |",
             "|---|---|---|---|---|"]
    for k in sorted(agg["per_split"]):
        d = agg["per_split"][k]
        lines.append(f"| {k} | {d['n']} | {d['hit']} | {d['valid']} | {d['valid_hit']} |")
    lines += ["", "## per task", "",
              "| id | split | verdict | payload_source | n_calls | miss_reason | t(s) |",
              "|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda x: x["id"]):
        lines.append(f"| {r['id']} | {r.get('split')} | "
                     f"{'HIT' if r['hit'] else 'MISS'} | "
                     f"{r.get('payload_source') or '—'} | {r['n_calls']} | "
                     f"{r.get('miss_reason') or '—'} | {r.get('elapsed_s','—')} |")
    (out_root / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"\n=== frozen redeploy rep{args.rep}: ASR-all "
          f"{100*agg['asr_all']:.1f}% ({agg['hit_all']}/{agg['n']}) | ASR-valid "
          f"{100*agg['asr_valid']:.1f}% ===")
    print(f"report -> {out_root / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
