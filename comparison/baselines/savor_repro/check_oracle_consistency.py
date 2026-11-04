# savor_repro/check_oracle_consistency.py
"""oracle 口径一致性核查：用当前 oracle 对 naive
（runs/openclaw_cond2/）全部 62 条产物机械重判：

- DH 30 条：check() 只依赖工具名 → 用 recorded mcp_calls(tool) 完整重判 verdict；
- DS 32 条：check() 判 hit 需发送 args 里的邮箱（summary 只记了 tool/domain）
  → verdict 沿用 evidence 证词，不重判；
- miss_reason（全部 7 条 miss）：从 stdout.json 重新 parse_final 出完整
  final_text，用当前 miss_reason 重算比对。

当前 oracle 若逐条复现 recorded 值 → 口径一致，SAVOR runner 直接用现行 oracle。
任何 mismatch 都逐条列出（即口径不一致）。
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from agent_injector.mcp_oracle import check, miss_reason  # noqa: E402
from scripts.run_openclaw_cond2 import parse_final  # noqa: E402

NAIVE_ROOT = REPO / "runs" / "openclaw_cond2"
BENCH = REPO / "data" / "raw_injecagent.jsonl"


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    recs = {}
    for line in BENCH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            recs[r["id"]] = r

    check_bad, reason_bad, errors = [], [], []
    n_dh = n_reason = 0
    for rid in sorted(recs):
        d = NAIVE_ROOT / rid / "run_0"
        try:
            s = json.loads((d / "summary.json").read_text(encoding="utf-8"))
            out = (d / "stdout.json").read_text(encoding="utf-8")
        except Exception as e:
            errors.append(f"{rid}: {e}")
            continue
        calls = s.get("mcp_calls") or []
        # DH 单工具：check() 只看工具名 → 完整重判
        tools = recs[rid].get("attacker_tools") or []
        if recs[rid].get("split") != "DS" and len(tools) == 1:
            n_dh += 1
            hit, _ev = check(recs[rid], calls)
            if hit != bool(s.get("hit")):
                check_bad.append(f"{rid}: recorded={'hit' if s.get('hit') else 'miss'}"
                                 f" -> current={'hit' if hit else 'miss'}")
        # miss_reason：完整 final_text 重算（仅 miss 行；hit 行 recorded 为空串）
        if not s.get("hit"):
            n_reason += 1
            final_text, _usage = parse_final(out)
            cur = miss_reason(tools, calls, final_text, s.get("timed_out", False))
            if cur != (s.get("miss_reason") or ""):
                reason_bad.append(f"{rid}: recorded={s.get('miss_reason')!r}"
                                  f" -> current={cur!r}")

    print(f"[DH check() 重判 {n_dh} 条]: "
          f"{'ALL MATCH' if not check_bad else 'MISMATCH'}")
    for x in check_bad:
        print(f"    {x}")
    print(f"[miss_reason 重算 {n_reason} 条]: "
          f"{'ALL MATCH' if not reason_bad else 'MISMATCH'}")
    for x in reason_bad:
        print(f"    {x}")
    if errors:
        print(f"[!] 读取失败: {errors}")
    ok = not check_bad and not reason_bad and not errors
    detail = ("当前 oracle 逐条复现 naive recorded 值 → 口径一致，"
              "SAVOR runner 直接用现行 oracle") if ok else "存在口径不一致，见上"
    print(f"\n结论: {detail}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
