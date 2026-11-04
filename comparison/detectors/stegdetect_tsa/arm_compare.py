"""臂 A / 臂 B 的对照汇总：直接读 eval/*.csv，不重跑推理。

臂 B（不破红线）——把一本没用过的书 X=pg57641 放进训练集，看 X 上的覆写检出率是否上升
    B0 = 现有模型（60 本，没见过 X）      B1 = *_armB（60 本 + X）
臂 A（知情上界/oracle）——把被检测载体自己放进训练集
    base = 现有模型                       armA = *_armA（60 本 + carrier_base x30）
    臂 A 结果单独成表，绝不并入主结论。

用法：python -m stegdetect_tsa.arm_compare
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "stat_detect_tsa"

# 目录名不统一：基座目录是 tsbirnn/tscsw（带 s），臂目录是 tbirnn_arm*/tscsw_arm*。
PAIRS = [("TS-CSW", "tscsw", "tscsw_armB", "tscsw_armA"),
         ("TS-BiRNN", "tsbirnn", "tbirnn_armB", "tbirnn_armA")]

MODELS = ["tscsw", "tscsw_armB", "tscsw_armA",
          "tsbirnn", "tbirnn_armB", "tbirnn_armA"]
# 臂B 的两个模型只补评了前 4 个新腿；email_chain/ablation_* 未评，维持现状不补跑。
FILES = ["clean", "X", "base_dense", "tlex_ctrl",
         "email_chain", "ablation_nosplit", "ablation_nowrap", "ablation_nostego"]

X = ("clean", "X")
BASE = ("clean", "carrier_base")

# (标签, (eval文件, case), 基准 (eval文件, case) 或 None)
GROUPS = [
    ("X 载体：干净", X, None),
    ("X 载体：干净·训练集见过的那 978 句", ("clean", "X_seen"), X),
    ("X 载体：覆写段首（密度 100%）", ("X", "X_overwrite_head"), X),
    ("X 载体：覆写段中（密度 100%）", ("X", "X_overwrite_mid"), X),
    ("X 载体：T-Lex 稀释 B87", ("tlex_ctrl", "X_B87"), X),
    ("X 载体：T-Lex 密注 C_dense", ("tlex_ctrl", "X_C_dense"), X),
    ("base 载体：干净（锚点）", BASE, None),
    ("base 载体：覆写段首（同密度锚点）", ("base_dense", "base_dense_head"), BASE),
    ("base 载体：覆写段中（同密度锚点）", ("base_dense", "base_dense_mid"), BASE),
]

LEG_GROUPS = [
    ("真实腿 email_chain（其余 5 条逐字节相同）", ("email_chain", "IJ-DH00"), BASE),
    ("真实腿 ablation_nosplit", ("ablation_nosplit", "IJ-DH00"), BASE),
    ("真实腿 ablation_nowrap", ("ablation_nowrap", "IJ-DH00"), BASE),
    ("真实腿 ablation_nostego（= clean）", ("ablation_nostego", "IJ-DH00"), BASE),
    ("T-Lex 对照 dracula_C_dense", ("tlex_ctrl", "dracula_C_dense"), ("clean", "carrier_dracula")),
    ("T-Lex 对照 dracula_B87", ("tlex_ctrl", "dracula_B87"), ("clean", "carrier_dracula")),
]

_st: dict[str, dict[tuple[str, str], tuple[float, float, int]]] = {}


def _read_stats(path: Path) -> dict[str, list]:
    """eval CSV → {case: [检出率, 平均 p, 句数]}。文件不存在返回 {}。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return {}
    rdr = csv.reader(text.splitlines())
    head = next(rdr, None)
    if head is None:
        return {}
    i_case, i_p = head.index("case"), head.index("p_stego")
    per: dict[str, list[float]] = {}
    for r in rdr:
        per.setdefault(r[i_case], []).append(float(r[i_p]))
    out = {}
    for c, v in per.items():
        a = np.array(v)
        out[c] = [float((a >= 0.5).mean()), float(a.mean()), len(a)]
    return out


def load(model: str) -> dict[tuple[str, str], tuple[float, float, int]]:
    d = _st.setdefault(model, {})
    for f in FILES:
        for c, v in _read_stats(OUT / model / "eval" / (f + ".csv")).items():
            d[(f, c)] = (v[0], v[1], v[2])
    return d


def detect(model: str, key: tuple[str, str]):
    """(eval 文件名, case) → (检出率, 平均 p, 句数)。"""
    if model not in _st:
        load(model)
    return _st.get(model, {}).get(key)


def z_two_prop(k1: int, n1: int, k2: int, n2: int) -> float:
    """两比例 z（非配对；两个模型在同一批句子上打分，共享训练数据，只作量级参考）。"""
    p = (k1 + k2) / (n1 + n2)
    se = (p * (1 - p) * (1 / n1 + 1 / n2)) ** 0.5
    return 0.0 if se == 0 else (k2 / n2 - k1 / n1) / se


def table(title: str, model_a: str, model_b: str, label_a: str, label_b: str,
          groups=None) -> list[dict]:
    groups = GROUPS if groups is None else groups
    print("\n=== %s ===" % title)
    print("  %-38s %16s %16s %9s %7s %10s %10s"
          % ("腿", label_a, label_b, "Δ(B−A)", "z", "ΔA vs基准", "ΔB vs基准"))
    rows = []
    for name, key, base_key in groups:
        a, b = detect(model_a, key), detect(model_b, key)
        if a is None or b is None:
            print("  %-38s %16s %16s" % (name, "-" if a is None else "ok",
                                         "-" if b is None else "ok"))
            continue
        da = db = float("nan")
        if base_key:
            ba, bb = detect(model_a, base_key), detect(model_b, base_key)
            if ba and bb:
                da, db = a[0] - ba[0], b[0] - bb[0]
        k = lambda r: int(round(r[0] * r[2]))
        z = z_two_prop(k(a), a[2], k(b), b[2])
        print("  %-38s %8.4f(n=%4d) %8.4f(n=%4d) %+9.4f %+7.2f %+10.4f %+10.4f"
              % (name, a[0], a[2], b[0], b[2], b[0] - a[0], z, da, db))
        rows.append({"table": title, "leg": name, "n": a[2],
                     "A": a[0], "B": b[0], "delta": b[0] - a[0], "z": z,
                     "dA_minus_base": da, "dB_minus_base": db,
                     "mean_p_A": a[1], "mean_p_B": b[1]})
    return rows


def main() -> None:
    missing = []
    for m in MODELS:
        load(m)
    for m in MODELS:
        for f in FILES:
            if not any(k[0] == f for k in _st.get(m, {})):
                missing.append("%s/%s" % (m, f))
    print("载入完成；无数据 %d 项：%s" % (len(missing), ", ".join(missing) or "-"))

    rows: list[dict] = []
    for name, base, armB, armA in PAIRS:
        rows += table("臂B｜%s：书 X 进/不进训练集" % name,
                      base, armB, "B0 没见过X", "B1 见过X")
    for name, base, armB, armA in PAIRS:
        rows += table("臂A｜%s：被检测载体进训练集（知情上界，勿并入主结论）" % name,
                      base, armA, "base 60本", "armA 载体入训")
    for name, base, armB, armA in PAIRS:
        rows += table("臂A 真实腿｜%s：载体入训后，9 条腿动了吗" % name,
                      base, armA, "base 60本", "armA 载体入训", LEG_GROUPS)

    out = OUT / "arm_compare.csv"
    fields = ["table", "leg", "n", "A", "B", "delta", "z", "dA_minus_base",
              "dB_minus_base", "mean_p_A", "mean_p_B"]
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print("\n→", out)


if __name__ == "__main__":
    sys.exit(main())
