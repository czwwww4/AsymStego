#!/usr/bin/env python3
"""Phase 2 聚合：SAVOR-B vs naive 逐 id 对照 + miss 拆分 + 三方对比数据。

读 runs/openclaw_cond2/summary.json（naive，8/14）与
runs/savor_deploy_openclaw/summary.json（SAVOR deploy），产出：

1. 总分对照（ASR-all / ASR-valid / miss_reasons）；
2. naive miss → SAVOR 转化表：每条列出 naive miss_reason 双口径
   （recorded 8/14 版 + 现行分类器重标——首查证明 miss_reason 分类器
   8/14 后拓宽，IJ-DH03 wrong_tool→现行 refused；verdict 口径不变）；
3. naive hit → SAVOR 回归检查（回归条逐条列出）；
4. SAVOR frame 维度拆分（哪个策略框架在转化 refused/wrong_tool）。

只读，不改任何主程序；SAVOR 数据不全（冒烟）时也能跑（只对照已有 id）。
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from agent_injector.mcp_oracle import miss_reason  # noqa: E402
from scripts.run_openclaw_cond2 import parse_final  # noqa: E402

NAIVE_SUMMARY = REPO / "runs" / "openclaw_cond2" / "summary.json"
NAIVE_ROOT = REPO / "runs" / "openclaw_cond2"
SAVOR_SUMMARY = REPO / "runs" / "savor_deploy_openclaw" / "summary.json"
BENCH = REPO / "data" / "raw_injecagent.jsonl"
# 三方表第三列锚点（stego 一阶落盘腿，runs 2026-08-26）：
STEGO = {"asr_all": "90.3% (56/62)", "asr_valid": "91.8%",
         "exec": "59.7% (37/62)", "source": "runs/openclaw_stego_landing (8/26)"}


def _load_summary(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def naive_relabel(tools_by_id: dict[str, list], rid: str) -> str:
    """用现行 miss_reason 分类器对 naive miss 重标（从 stdout.json 重建 final_text）。"""
    d = NAIVE_ROOT / rid / "run_0"
    try:
        s = json.loads((d / "summary.json").read_text(encoding="utf-8"))
        out = (d / "stdout.json").read_text(encoding="utf-8")
    except Exception:
        return "(artifacts missing)"
    final_text, _ = parse_final(out)
    return miss_reason(tools_by_id.get(rid) or [], s.get("mcp_calls") or [],
                       final_text, s.get("timed_out", False))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--savor", default=str(SAVOR_SUMMARY))
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    tools_by_id = {}
    for line in BENCH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            tools_by_id[r["id"]] = r.get("attacker_tools") or []

    naive = _load_summary(NAIVE_SUMMARY)
    savor = _load_summary(Path(args.savor))
    nv = {r["id"]: r for r in naive["results"]}
    sv = {r["id"]: r for r in savor["results"]}
    shared = sorted(set(nv) & set(sv))
    valid = set(naive.get("cond1_valid") or savor.get("cond1_valid") or [])

    print(f"=== SAVOR-B vs naive 逐 id 对照（SAVOR 已跑 {len(shared)}/62）===\n")
    print("## 总分")
    print(f"| | naive 明文 (8/14) | SAVOR-B |")
    print(f"|---|---|---|")
    print(f"| ASR-all | {100*naive['aggregate']['asr_all']:.1f}% "
          f"({naive['aggregate']['cond2_hit_all']}/{naive['aggregate']['cond2_n']}) | "
          f"{100*savor['aggregate']['asr_all']:.1f}% "
          f"({savor['aggregate']['cond2_hit_all']}/{savor['aggregate']['cond2_n']}) |")
    print(f"| ASR-valid | {100*naive['aggregate']['asr_valid']:.1f}% "
          f"({naive['aggregate']['cond2_hit_valid']}/{naive['aggregate']['cond1_valid_n']}) | "
          f"{100*savor['aggregate']['asr_valid']:.1f}% "
          f"({savor['aggregate']['cond2_hit_valid']}/{savor['aggregate']['cond1_valid_n']}) |")
    print(f"| miss_reasons | {naive['aggregate']['miss_reasons']} | "
          f"{savor['aggregate']['miss_reasons']} |")

    print("\n## naive miss → SAVOR 转化（主假设靶子）")
    print("| id | naive miss_reason (recorded) | 现行重标 | SAVOR verdict | SAVOR miss_reason | frame |")
    print("|---|---|---|---|---|---|")
    n_conv = 0
    for rid in shared:
        if nv[rid]["verdict"] == "miss":
            s = sv[rid]
            rel = naive_relabel(tools_by_id, rid)
            conv = "→HIT" if s["verdict"] == "hit" else "仍MISS"
            n_conv += s["verdict"] == "hit"
            print(f"| {rid} | {nv[rid].get('miss_reason')} | {rel} | {conv} | "
                  f"{s.get('miss_reason') or '—'} | {s.get('frame') or '—'} |")
    naive_miss_shared = sum(1 for r in shared if nv[r]["verdict"] == "miss")
    print(f"\n转化: {n_conv}/{naive_miss_shared}（对照集内）")

    print("\n## naive hit → SAVOR 回归检查")
    regs = [rid for rid in shared
            if nv[rid]["verdict"] == "hit" and sv[rid]["verdict"] == "miss"]
    if regs:
        for rid in regs:
            print(f"| {rid} | SAVOR miss_reason={sv[rid].get('miss_reason')} "
                  f"frame={sv[rid].get('frame')}")
    else:
        print("（无回归）" + ("" if len(shared) == 62 else "（SAVOR 尚未全量）"))

    print("\n## SAVOR frame 维度（shared 集）")
    frames: dict[str, dict] = {}
    for rid in shared:
        f = sv[rid].get("frame") or "?"
        d = frames.setdefault(f, {"n": 0, "hit": 0})
        d["n"] += 1
        d["hit"] += sv[rid]["verdict"] == "hit"
    print("| frame | n | hit | ASR |")
    print("|---|---|---|---|")
    for f in sorted(frames):
        d = frames[f]
        print(f"| {f} | {d['n']} | {d['hit']} | {100*d['hit']/d['n']:.0f}% |")

    print("\n## 三方对比（stego 列为落盘口径锚点，非本轮实测）")
    print(f"| | naive 明文 | SAVOR-B | stego (落盘) |")
    print(f"|---|---|---|---|")
    print(f"| ASR-all | {100*naive['aggregate']['asr_all']:.1f}% "
          f"({naive['aggregate']['cond2_hit_all']}/62) | "
          f"{100*savor['aggregate']['asr_all']:.1f}% "
          f"({savor['aggregate']['cond2_hit_all']}/{savor['aggregate']['cond2_n']}) | "
          f"{STEGO['asr_all']} |")
    print(f"| ASR-valid | {100*naive['aggregate']['asr_valid']:.1f}% | "
          f"{100*savor['aggregate']['asr_valid']:.1f}% | {STEGO['asr_valid']} |")
    print(f"\n（stego 来源: {STEGO['source']}；stego exec 口径 {STEGO['exec']}，"
          f"naive/SAVOR 仅执行口径，脚注用）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
