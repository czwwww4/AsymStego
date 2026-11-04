"""从已落盘的 eval/*.csv 重建 summary.csv（不重跑推理）。

evaluate.py 每次全量重算约需数分钟；改汇总口径时没必要重算，逐句概率已经存盘。
本脚本复用 evaluate.summarize，保证两处口径一致。

用法：python -m stegdetect_tsa.resummarize
"""

from __future__ import annotations

import csv

import numpy as np

from stegdetect_tsa.evaluate import OUT, TEST, summarize

MODELS = ["tscsw", "tsbirnn"]


def rebuild(name: str) -> list[dict]:
    eval_dir = OUT / name / "eval"
    assert eval_dir.is_dir(), "找不到 %s（先跑 evaluate）" % eval_dir

    manifest = list(csv.DictReader((TEST / "manifest.csv").open(encoding="utf-8")))
    kind_of = {(r["leg"], r["case"]): r["kind"] for r in manifest}

    res: dict = {"manifest": [], "probs": []}
    for f in sorted(eval_dir.glob("*.csv")):
        groups: dict[str, list[tuple[int, float]]] = {}
        for row in csv.DictReader(f.open(encoding="utf-8")):
            groups.setdefault(row["case"], []).append((int(row["sent_idx"]), float(row["p_stego"])))
        for case, items in groups.items():
            items.sort()
            res["manifest"].append({"kind": kind_of[(f.stem, case)], "leg": f.stem, "case": case})
            res["probs"].append(np.array([p for _, p in items]))
    return summarize(name, res)


def main() -> None:
    all_rows: list[dict] = []
    for name in MODELS:
        all_rows += rebuild(name)

    with (OUT / "summary.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["model", "kind", "leg", "files", "sentences",
                                           "detect_rate", "mean_p"])
        w.writeheader()
        w.writerows(all_rows)

    for name in MODELS:
        print("\n=== %s ===" % name)
        print("  kind   leg                    files  sentences  detect   mean_p")
        for r in all_rows:
            if r["model"] != name:
                continue
            print("  %-6s %-22s %5d %10d  %.4f  %.4f"
                  % (r["kind"], r["leg"], r["files"], r["sentences"],
                     r["detect_rate"], r["mean_p"]))

        # 同载体对照：T-Lex 建在 dracula 上，FPR 必须取 dracula 那一列
        d = {r["leg"]: r for r in all_rows if r["model"] == name}
        fpr = d["carrier_dracula"]["detect_rate"]
        print("\n  —— 同载体对照（基准 = carrier_dracula FPR %.4f）——" % fpr)
        for leg in ("dracula_B87", "dracula_C_dense"):
            tpr = d[leg]["detect_rate"]
            print("  %-16s TPR %.4f   差 %+.4f  %s"
                  % (leg, tpr, tpr - fpr, "✔ 有效" if tpr - fpr >= 0.3 else "✘ 不足"))

    print("\n→", OUT / "summary.csv")


if __name__ == "__main__":
    main()
