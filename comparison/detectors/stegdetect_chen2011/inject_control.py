"""决定性正对照：把同义词替换注入到攻击 cover 本身的文本里。

攻击 cover 的载荷钉在段首、用任意外来词（非近义词）覆盖，且总量只占约 906 个
词典命中位的 10%。本对照在同一条 cover 文本上做三件事，把"机制"和"体量"分开：

  A. 原样 cover                     —— 检测器看到的现状
  B. T-Lex 同义词替换 n 处，
     检测器扫全文（与 A 同口径）    —— 同体量、不同机制
  C. T-Lex 同义词替换 n 处，
     检测器只看前 n 处（论文口径）  —— 同机制、论文操作点

若 B 也测不出而 C 测得出，说明失明主要来自体量稀释；若 B 测得出，说明
失明来自机制不同（换成同义词替换就现形）。
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

from . import tlex
from .apply_covers import COVER_LEGS, OUT, ROOT, paragraph_tokens
from .features import Detector


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-leg", type=int, default=8)
    ap.add_argument("--sub", type=int, default=87, help="目标改动词数（对齐攻击 cover 实测改动量）")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    det = Detector.load()
    sd = det.sd
    rng = random.Random(args.seed)
    rows: list[dict] = []

    for leg, pattern in COVER_LEGS[:1] + COVER_LEGS[2:3]:  # email_chain + chain_sf
        files = sorted(ROOT.glob(pattern))[: args.per_leg]
        for path in files:
            tokens, _starts = paragraph_tokens(path.read_text(encoding="utf-8", errors="replace"))
            if not tokens:
                continue
            base = det.features(tokens)
            if not base:
                continue

            # 自适应：T-Lex 每位约 57% 会真的改词，放大访问数直到改动词数 ≈ 目标
            mpos, changed, stego = args.sub, 0, tokens
            while mpos <= 4 * args.sub:
                value = tlex.random_message(mpos, sd, tokens, rng)
                stego, changed = tlex.embed(tokens, sd, value, max_positions=mpos)
                if changed >= args.sub:
                    break
                mpos += 20

            rows.append({"leg": leg, "file": path.name, "variant": "A_原样cover", **base})
            rows.append({
                "leg": leg, "file": path.name, "variant": f"B_TLex{args.sub}_扫全文",
                **det.features(stego),
            })
            rows.append({
                "leg": leg, "file": path.name, "variant": f"C_TLex{args.sub}_只看前{mpos}",
                **det.features(stego, max_positions=mpos),
            })
            r = rows[-1]
            print(
                f"  {leg}/{path.parent.parent.name}: 改动 {changed} 处(访问{mpos}) | "
                f"A κ={rows[-3]['kappa']:.3f} θ={rows[-3]['theta']:.0f} | "
                f"B κ={rows[-2]['kappa']:.3f} θ={rows[-2]['theta']:.0f} | "
                f"C κ={r['kappa']:.3f} θ={r['theta']:.0f}"
            )

    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "inject_control.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n{'变体':<24}{'n':>4}{'κ 均值':>10}{'θ 均值':>14}")
    agg: dict[str, list] = {}
    for r in rows:
        agg.setdefault(r["variant"], []).append(r)
    for variant, rs in agg.items():
        k = sum(x["kappa"] for x in rs) / len(rs)
        t = sum(x["theta"] for x in rs) / len(rs)
        print(f"{variant:<24}{len(rs):>4}{k:>10.3f}{t:>14.0f}")
    print(f"\n→ {OUT / 'inject_control.csv'}")


if __name__ == "__main__":
    main()
