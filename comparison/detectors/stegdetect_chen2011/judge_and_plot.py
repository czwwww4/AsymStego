"""用标定出的两套判决规则（SVM + 阈值）判 cover，并出 κ–θ 分布图。

判决规则（两套都出）：
  SVM   标定集训练的 RBF-SVM，decision_function > 0 判为隐写
  阈值  κ < τ_κ 或 θ > τ_θ 判为隐写；τ 由标定集 clean 样本的分位数定，
        取"正常区"上界（τ_κ = clean κ 的 1% 分位，τ_θ = clean θ 的 99% 分位），
        即允许 1% 的干净文本误报。
"""

from __future__ import annotations

import csv
import json
import pickle
from pathlib import Path

import numpy as np

from .apply_covers import OUT, ROOT

CACHE = Path(__file__).with_name("_cache")
FIG_DIR = OUT / "figs"


def load_calibration() -> tuple[list[dict], object]:
    with (CACHE / "calibration.pkl").open("rb") as fh:
        blob = pickle.load(fh)
    return blob["rows"], blob["model"]


def load_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["kappa"] = float(r["kappa"])
        r["theta"] = float(r["theta"])
    return rows


def main() -> None:
    cal_rows, clf = load_calibration()
    clean = [r for r in cal_rows if r["label"] == "clean"]
    stego = [r for r in cal_rows if r["label"] == "stego"]

    k_clean = np.array([r["kappa"] for r in clean])
    t_clean = np.array([r["theta"] for r in clean])
    tau_k = float(np.quantile(k_clean, 0.01))
    tau_t = float(np.quantile(t_clean, 0.99))

    def judge(k: float, t: float) -> bool:
        return bool(k < tau_k or t > tau_t)

    lines: list[str] = []
    p = lines.append

    p("# 判决规则（由标定集导出）")
    p("")
    p(f"- 标定集：clean n={len(clean)}，stego n={len(stego)}")
    p(
        f"- clean  κ = {k_clean.mean():.3f} ± {k_clean.std():.3f}，"
        f"θ = {t_clean.mean():.0f}（中位 {np.median(t_clean):.0f}）"
    )
    ks = np.array([r["kappa"] for r in stego])
    ts = np.array([r["theta"] for r in stego])
    p(
        f"- stego(30/80 替换) κ = {ks.mean():.3f} ± {ks.std():.3f}，"
        f"θ = {ts.mean():.0f}（中位 {np.median(ts):.0f}）"
    )
    p(f"- 阈值规则：κ < {tau_k:.3f} 或 θ > {tau_t:.0f} → 判隐写（干净文本误报率约 1%）")
    p("")

    def svm_judge(k: float, t: float) -> bool:
        return bool(clf.decision_function([[k, t]])[0] > 0)

    def summarize(name: str, rows: list[dict]) -> dict:
        n = len(rows)
        k = np.array([r["kappa"] for r in rows])
        t = np.array([r["theta"] for r in rows])
        svm_pos = sum(svm_judge(r["kappa"], r["theta"]) for r in rows)
        thr_pos = sum(judge(r["kappa"], r["theta"]) for r in rows)
        p(
            f"| {name} | {n} | {k.mean():.3f} | {np.median(k):.3f} | "
            f"{t.mean():.0f} | {np.median(t):.0f} | "
            f"{svm_pos}/{n} = {100*svm_pos/n:.1f}% | {thr_pos}/{n} = {100*thr_pos/n:.1f}% |"
        )
        return {
            "n": n, "kappa_mean": float(k.mean()), "theta_mean": float(t.mean()),
            "svm_stego": svm_pos, "thr_stego": thr_pos,
        }

    p("## 各腿判决")
    p("")
    p("| 组 | n | κ 均值 | κ 中位 | θ 均值 | θ 中位 | SVM 判隐写 | 阈值判隐写 |")
    p("|---|---|---|---|---|---|---|---|")
    summary: dict[str, dict] = {}
    summary["标定_clean"] = summarize("标定 clean（对照）", clean)
    summary["标定_stego"] = summarize("标定 stego（对照）", stego)

    cover_rows = load_csv(OUT / "features.csv")
    by_leg: dict[str, list[dict]] = {}
    for r in cover_rows:
        by_leg.setdefault(r["leg"], []).append(r)
    for leg, rows in by_leg.items():
        summary[leg] = summarize(leg, rows)

    inj_path = OUT / "inject_control.csv"
    if inj_path.exists():
        p("")
        p("## 注入正对照（同一批 cover 文本）")
        p("")
        p("| 变体 | n | κ 均值 | κ 中位 | θ 均值 | θ 中位 | SVM 判隐写 | 阈值判隐写 |")
        p("|---|---|---|---|---|---|---|---|")
        by_var: dict[str, list[dict]] = {}
        for r in load_csv(inj_path):
            if r["file"]:
                by_var.setdefault(r["variant"], []).append(r)
        for var, rows in by_var.items():
            summary[f"inj::{var}"] = summarize(var, rows)

    text = "\n".join(lines)
    (OUT / "judgement.md").write_text(text, encoding="utf-8")
    (OUT / "judgement.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(text)
    print(f"\n→ {OUT / 'judgement.md'}")

    # ---- κ–θ 分布图 ----
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(9, 6))
    ax.scatter(k_clean, t_clean, s=18, c="#2b8cbe", alpha=0.55, label=f"标定 clean (n={len(clean)})")
    ax.scatter(ks, ts, s=22, c="#e34a33", alpha=0.65, marker="^", label=f"标定 T-Lex stego (n={len(stego)})")

    palette = {
        "email_chain": "#111111", "web_chain": "#555555", "chain_sf": "#7b3294",
        "ablation_nostego": "#1a9850", "ablation_nowrap": "#66bd63",
        "ablation_nosplit": "#d9ef8b", "email_solve": "#fdae61",
        "email_strong": "#f46d43", "email_summarize": "#a50026",
        "clean_carrier": "#2166ac",
    }
    for leg, rows in by_leg.items():
        ax.scatter(
            [r["kappa"] for r in rows], [r["theta"] for r in rows],
            s=16, alpha=0.7, c=palette.get(leg, "#999999"), label=f"cover: {leg} (n={len(rows)})",
        )
    if inj_path.exists():
        for var, rows in by_var.items():
            ax.scatter(
                [r["kappa"] for r in rows], [r["theta"] for r in rows],
                s=60, marker="x", linewidths=1.6, c="#000000", label=f"注入: {var}",
            )

    ax.axvline(tau_k, ls="--", c="gray", lw=1)
    ax.axhline(tau_t, ls="--", c="gray", lw=1)
    ax.set_yscale("symlog", linthresh=10)
    ax.set_xlabel("κ  (CMR, 越大越正常)")
    ax.set_ylabel("θ  (CMD, 越小越正常, symlog)")
    ax.set_title("Chen 2011 检测器：攻击 cover vs 标定区 vs 同文本注入正对照")
    ax.legend(fontsize=7, loc="upper left", ncol=2, framealpha=0.9)
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "kappa_theta_scatter.png", dpi=150)
    print(f"→ {FIG_DIR / 'kappa_theta_scatter.png'}")


if __name__ == "__main__":
    main()
