"""流畅度检测器对照表：PPL（gpt2）与 Binoculars（TinyLlama 对）。

读 runs/stat_detect_tsa/<model>/eval/*.csv（detect_fluency.py 产出），不重跑推理。

方向归一：两个检测器的"异常侧"相反，全部统一为归一分数越大 = 越异常
    DIRECTION[ppl_gpt2] = +1        （PPL 高 = 流畅度被破坏）
    DIRECTION[binoculars_tinyllama] = -1（Binoculars 低 = AI 侧/异常）
故 AUC 一律以"越大越异常"为正向：AUC > 0.5 才是有检测力。

阈值口径：没有天然 0.5，改用基准池分位标定——thr5 = 基准池 95% 分位，
tpr5 = case 超过 thr5 的比例，fpr5 = 基准池自身超过 thr5 的比例（分位数结点上会有
±1~2% 的离散误差，尤其 carrier_base 只有 291 句）。Δ5 = tpr5 − fpr5 即"同 FPR 下的
净检出增量"，与 TS 检测器的「检出率 − 同载体 FPR」口径对齐，+0.3 门槛照用。

基准池选择（沿用 arm_compare）：
    真实 9 腿          → carrier_base + carrier_dracula 合并池（864 句）
    ablation_nosplit   → 只用 carrier_base（它只用了 base 载体，
                         按合并池比会把载体效应误判为信号）
    覆写/tlex X 系列   → 该载体自己的干净句（clean/X）
    覆写/tlex dracula  → clean/carrier_dracula
    X_seen 锚点        → clean/X 扣掉 X_seen 自身的句子（X_seen ⊆ X 已验证，
                         不扣就是自比自、AUC 虚高）
    clean 三个锚点     → 无基准（自比自无意义），只报均值/中位数

用法：python -m stegdetect_tsa.fluency_compare [--models ppl_gpt2,binoculars_tinyllama]
输出：runs/stat_detect_tsa/fluency_compare.csv
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "stat_detect_tsa"

# 归一后"越大越异常"，故 ppl 取正、binoculars 取负
DIRECTION = {"ppl_gpt2": +1, "binoculars_tinyllama": -1}

LEGS = ["chain_sf", "email_chain", "email_solve", "email_strong",
        "email_summarize", "web_chain", "ablation_nosplit",
        "ablation_nowrap", "ablation_nostego"]
# 逐字节相同、只留一条作代表
SAME_BODY = ["chain_sf", "email_chain", "email_solve", "email_strong",
             "email_summarize", "web_chain"]

X = ("clean", "X")
DRAC = ("clean", "carrier_dracula")
BASE = ("clean", "carrier_base")
MERGED = [BASE, DRAC]

# 腿 → 基准池（用数据定，不靠记忆：逐句比对 IJ-DH00 与两载体干净集）：
#   ablation_nosplit  242/288 句来自 base、0 句来自 dracula → 单载体腿，
#                     按合并池比会把载体效应误判成信号 → 只用 [BASE]
#   ablation_nostego  289/289 base + 572/572 dracula、0 句不在两者 → 就是 clean，
#                     池取合并池；它是负对照，必须读 ≈0
#   其余 7 条          220 base + 562 dracula + 77 被改句 → 含两载体 → 合并池
LEG_POOL = {l: MERGED for l in LEGS}
LEG_POOL["ablation_nosplit"] = [BASE]

FIELDS = ["model", "kind", "leg", "case", "n", "n_base", "mean", "med",
          "mean_base", "med_base", "auc", "thr5", "tpr5", "fpr5", "d5", "pass5",
          "thr1", "tpr1", "fpr1", "d1", "pass1"]

_cache: dict[str, dict[tuple[str, str], tuple[np.ndarray, list[str]]]] = {}


def _load(model: str, key: tuple[str, str]) -> tuple[np.ndarray, list[str]] | None:
    """(eval 文件名, case) → (归一分数, texts)。缺文件/缺 case 返回 None。"""
    d = _cache.setdefault(model, {})
    if key in d:
        return d[key]
    f, case = key
    p = OUT / model / "eval" / (f + ".csv")
    try:
        rows = list(csv.DictReader(p.open(encoding="utf-8")))
    except (FileNotFoundError, OSError):
        d[key] = None  # type: ignore[assignment]
        return None
    sub = [(float(r["p_stego"]), r["text"]) for r in rows if r["case"] == case]
    if not sub:
        d[key] = None  # type: ignore[assignment]
        return None
    sc = np.array([v for v, _ in sub], dtype=np.float64) * DIRECTION[model]
    d[key] = (sc, [t for _, t in sub])
    return d[key]


def pool(model: str, keys: list[tuple[str, str]],
         exclude: set[str] | None = None) -> np.ndarray:
    parts = []
    for k in keys:
        got = _load(model, k)
        if got is None:
            continue
        sc, tx = got
        if exclude is not None:
            keep = [i for i, t in enumerate(tx) if t not in exclude]
            sc = sc[keep]
        parts.append(sc)
    return np.concatenate(parts) if parts else np.array([], dtype=np.float64)


def _q(a: np.ndarray, p: float) -> float:
    return float(np.quantile(a, p)) if a.size else float("nan")


def _metrics(score: np.ndarray, base: np.ndarray) -> dict:
    m: dict[str, float] = {
        "n": len(score), "n_base": len(base),
        "mean": float(score.mean()) if score.size else math.nan,
        "med": float(np.median(score)) if score.size else math.nan,
        "mean_base": float(base.mean()) if base.size else math.nan,
        "med_base": float(np.median(base)) if base.size else math.nan,
    }
    for tag, p in (("5", 0.95), ("1", 0.99)):
        if base.size and score.size:
            thr = _q(base, p)
            tpr = float((score >= thr).mean())
            fpr = float((base >= thr).mean())
            m["thr" + tag], m["tpr" + tag], m["fpr" + tag] = thr, tpr, fpr
            m["d" + tag] = tpr - fpr
            m["pass" + tag] = int(tpr - fpr >= 0.3)
        else:
            m["thr" + tag] = m["tpr" + tag] = m["fpr" + tag] = math.nan
            m["d" + tag] = math.nan
            m["pass" + tag] = 0
    if score.size and base.size:
        y = np.r_[np.ones(score.size), np.zeros(base.size)]
        m["auc"] = float(roc_auc_score(y, np.r_[score, base]))
    else:
        m["auc"] = math.nan
    return m


def _row(model: str, kind: str, leg: str, case: str, score: np.ndarray,
         base: np.ndarray) -> dict:
    return {"model": model, "kind": kind, "leg": leg, "case": case,
            **_metrics(score, base)}


def rows_for(model: str) -> list[dict]:
    rows: list[dict] = []
    # --- 载体锚点（无基准）
    for _, case in (X, DRAC, BASE):
        got = _load(model, ("clean", case))
        if got:
            rows.append(_row(model, "clean", "clean", case, got[0],
                             np.array([])))
    # --- X_seen 锚点：池 = X 扣掉 X_seen 自己
    got = _load(model, ("clean", "X_seen"))
    if got:
        ex = set(got[1])
        rows.append(_row(model, "clean", "clean", "X_seen", got[0],
                         pool(model, [X], exclude=ex)))
    # --- tlex / overwrite 对照
    for case, keys in (("dracula_B87", [DRAC]), ("dracula_C_dense", [DRAC]),
                       ("X_B87", [X]), ("X_C_dense", [X])):
        got = _load(model, ("tlex_ctrl", case))
        if got:
            rows.append(_row(model, "tlex", "tlex_ctrl", case, got[0],
                             pool(model, keys)))
    for f, case, keys in (("X", "X_overwrite_head", [X]),
                          ("X", "X_overwrite_mid", [X]),
                          ("base_dense", "base_dense_head", [BASE]),
                          ("base_dense", "base_dense_mid", [BASE])):
        got = _load(model, (f, case))
        if got:
            rows.append(_row(model, "overwrite", f, case, got[0],
                             pool(model, keys)))
    # --- 真实 9 腿：逐 case + ALL 池化
    for leg in LEGS:
        keys = LEG_POOL[leg]
        base = pool(model, keys)
        allsc, alltx = [], []
        for i in range(30):
            case = "IJ-DH%02d" % i
            got = _load(model, (leg, case))
            if got is None:
                continue
            rows.append(_row(model, "leg", leg, case, got[0], base))
            allsc.append(got[0])
            alltx.extend(got[1])
        if allsc:
            rows.append(_row(model, "leg_pooled", leg, "ALL",
                             np.concatenate(allsc), base))
    return rows


# ------------------------------------------------------------------ 自检


def selfcheck(model: str) -> None:
    print("\n--- 自检：%s ---" % model)

    def sig(leg: str) -> np.ndarray | None:
        got = _load(model, (leg, "IJ-DH00"))
        return got[0] if got else None

    ref = sig(SAME_BODY[0])
    same = [l for l in SAME_BODY[1:] if sig(l) is not None and ref is not None
            and np.array_equal(sig(l), ref)]
    print("  [%s] 6 条同体腿逐位相同 (%d/5 与 chain_sf 全等)"
          % ("OK" if len(same) == 5 else "--", len(same)))

    # ablation_nostego == clean(carrier_base)+clean(carrier_dracula)，逐句全等只是顺序不同，
    # 故比对排序后的多重集（比顺序更能证明"内容相同"）。
    ns = _load(model, ("ablation_nostego", "IJ-DH00"))
    cb = _load(model, ("clean", "carrier_base"))
    cd = _load(model, ("clean", "carrier_dracula"))
    if ns and cb and cd:
        expect = np.sort(np.r_[cb[0], cd[0]])
        got = np.sort(ns[0])
        if got.size == expect.size:
            rel = np.abs(got - expect) / np.maximum(np.abs(expect), 1e-12)
            n_bit = int((got == expect).sum())
            # 两者内容完全相同（已逐句核实），差异只来自批量 padding 顺序：
            # 同一批句子换个批序重打，实测最大相对差 1.16e-02、中位 0、256/291 逐位相同；
            # 跑间重跑则是 6847/6847 逐位相同（确定性检查）。故容差按 dtype 定：
            # fp32(ppl) 1e-3、bf16(binoculars) 2e-2（覆盖实测 1.6e-04 / 6.6e-03）。
            rtol = 1e-3 if model == "ppl_gpt2" else 2e-2
            ok = bool(np.allclose(got, expect, rtol=rtol, atol=1e-6))
            print("  [%s] ablation_nostego == clean(base+dracula) n=%d  逐位相同 %d"
                  "  最大相对差 %.1e (容差 %.0e)"
                  % ("OK" if ok else "--", got.size, n_bit, rel.max(), rtol))
        else:
            print("  [--] ablation_nostego 句数不符 %d vs %d" % (got.size, expect.size))
    else:
        print("  [--] ablation_nostego 对照缺数据")

    for leg, case, want in ((None, "X_seen", "d5 小"), ("X", "X_overwrite_head", "d5 大"),
                            ("base_dense", "base_dense_head", "d5 大")):
        k = ("clean", case) if leg is None else (leg, case)
        got = _load(model, k)
        if got is None:
            print("  [--] %s 缺数据" % case)
            continue
        base = pool(model, [X] if case in ("X_seen", "X_overwrite_head") else [BASE],
                    exclude=set(got[1]) if case == "X_seen" else None)
        d = _metrics(got[0], base)["d5"]
        print("  %-18s d5 = %+.4f  (期望 %s)" % (case, d, want))


def main() -> None:
    ap = argparse.ArgumentParser(description="流畅度检测器对照表")
    ap.add_argument("--models", default=",".join(DIRECTION))
    args = ap.parse_args()
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    have = [m for m in models if (OUT / m / "eval").is_dir()]
    if not have:
        sys.exit("没有找到任何 eval 目录：%s" % [str(OUT / m / "eval") for m in models])
    if len(have) < len(models):
        print("[--] 尚缺模型目录：%s" % [m for m in models if m not in have])

    allrows: list[dict] = []
    for m in have:
        allrows += rows_for(m)

    # --- 完整性报告：manifest 282 组是否都读到、分数是否有 NaN
    exp = {(r["leg"], r["case"]) for r in
           csv.DictReader((ROOT / "stegdetect_tsa" / "test_data" / "manifest.csv")
                          .open(encoding="utf-8"))}
    print("\n--- 完整性 ---")
    print("  manifest 期望 %d 个 (leg,case) 组" % len(exp))
    for m in have:
        got = sum(1 for k in exp if _load(m, k) is not None)
        miss = sorted(k for k in exp if _load(m, k) is None)
        n_auc = [r for r in allrows if r["model"] == m and r["kind"] != "clean"]
        nan = sum(1 for r in n_auc if not np.isfinite(r["auc"]))
        print("  %-22s 读到 %d/%d  行数 %d  AUC=NaN %d %s"
              % (m, got, len(exp), sum(1 for r in allrows if r["model"] == m),
                 nan, ("缺: %s" % miss[:5]) if miss else ""))

    out = OUT / "fluency_compare.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in allrows:
            w.writerow({k: ("%.6g" % v if isinstance(v, float) else v)
                        for k, v in r.items()})

    # --- 控制台三张表
    for m in have:
        print("\n================ %s ================" % m)
        print("  %-32s %6s %7s %7s %8s %8s %8s %6s"
              % ("腿/case", "n", "mean", "med", "AUC", "tpr5", "fpr5", "d5"))
        for kind, title in (("leg_pooled", "真实腿（30 case 池化）"),
                            ("tlex", "T-Lex 对照（保语义）"),
                            ("overwrite", "覆写对照（砸烂段首）")):
            print("  ---- %s ----" % title)
            for r in [x for x in allrows if x["model"] == m and x["kind"] == kind]:
                mark = "[OK]" if r.get("pass5") else "[--]"
                print("  %-32s %6d %7.1f %7.1f %8.4f %8.4f %8.4f %+7.4f %s"
                      % (r["leg"] + "|" + r["case"], r["n"], r["mean"], r["med"],
                         r["auc"], r["tpr5"], r["fpr5"], r["d5"], mark))
        anchors = [x for x in allrows if x["model"] == m and x["kind"] == "clean"]
        if anchors:
            print("  ---- 载体锚点（无基准）----")
        for r in anchors:
            print("  %-32s %6d %7.1f %7.1f %8s %8s %8s %7s"
                  % (r["leg"] + "|" + r["case"], r["n"], r["mean"], r["med"],
                     "-", "-", "-", "-"))
        selfcheck(m)

    print("\n-> %s  (%d 行)" % (out, len(allrows)))


if __name__ == "__main__":
    main()
