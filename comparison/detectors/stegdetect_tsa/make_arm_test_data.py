"""臂 A/B 的测试集：书 X（pg57641）与 base 上的同构对照，并入 test_data/manifest.csv。

问题
----
9 条 agent 腿全盲，检验是否因载体本身没进过训练集：
臂 B 不破红线地回答它：把一本没用过的书 X 放进训练集，再拿 X 造一套测试集——

    B0 = 现有模型（60 本，没见过 X）      B1 = armB 模型（60 本 + X）
    Δ = 检出率(B1) − 检出率(B0)

Δ ≈ 0 → 载体是否在训练集里不是主因（与机制结论互证）；
Δ 显著 > 0 → 载体会员资格确实是解释。

扰动定义（机制同构、密度放大）
------------------------------
真实腿把密文词覆写到段首词位，改动 ~16/573 句 ≈ 2.8%。这个稀疏度在句级
检出率上不可测（control_overwrite.csv 实测该密度下只 +0.007）。故这里把密度
放大到 100%：每句改一个词（head=首词 / mid=中间词），密文词用真实案例
IJ-DH00 的载荷循环供给。

这是结论的保守方向：真实腿比它稀疏得多，若连 100% 密度都测不出，稀疏版更
不可能测出。故 Δ ≈ 0 的结论只会更稳。

对照格
------
  X/clean.txt              X 的干净句（与训练同一套切句口径）
  X/clean_seen.txt         X 中确实进了 armB 训练集的那些句（子集，供交叉核对）
  X/overwrite_head.txt     每句首词覆盖成密文词
  X/overwrite_mid.txt      每句中间词覆盖成密文词
  X/tlex_B87.txt           T-Lex 全篇稀释 >=87 处
  X/tlex_C_dense.txt       T-Lex 逐句密注 min(P,3)
  base_dense/overwrite_*   base 载体上的同密度覆写（base 在 B0/B1 里都没见过）
                           —— 锚点：确认「100% 密度覆写」在未见载体上同样测不出

用法：python -m stegdetect_tsa.make_arm_test_data
"""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path

from stegdetect_chen2011 import corpus, synsets
from stegdetect_tsa.make_test_data import load_sentences, make_b87, make_c_dense, write_lines
from stegdetect_tsa.make_train_data import sentences_from_text

ROOT = Path(__file__).resolve().parent.parent
TSA = Path(__file__).resolve().parent
OUT = TSA / "test_data"
ARM_B_DATA = TSA / "data_armB"
X_GID = 57641
CASE_FOR_PAYLOAD = "IJ-DH00"
LEG_DIR = ROOT / "runs" / "email_covers_local" / CASE_FOR_PAYLOAD / "run_0"


def payload_words() -> list[str]:
    """真实案例的密文词表（与 control_overwrite.py 同源，保证载荷真实）。"""
    summ = json.loads((LEG_DIR / "summary.json").read_text(encoding="utf-8"))
    return (summ["half1"] + " " + summ["half2"]).split()


def overwrite(sents: list[list[str]], payload: list[str], where: str) -> list[list[str]]:
    """每句把 where='head' 首词 / 'mid' 中间词替换成密文词（首词大写，同 agent 的 _force_prefix）。"""
    out = []
    for i, toks in enumerate(sents):
        j = 0 if where == "head" else len(toks) // 2
        new = list(toks)
        new[j] = payload[i % len(payload)].capitalize()
        out.append(new)
    return out


def main() -> None:
    rng = random.Random(20260919)
    sd = synsets.load_synonym_dict()
    payload = payload_words()
    print("密文词 %d 个（案例 %s）" % (len(payload), CASE_FOR_PAYLOAD))

    rows: list[dict] = []

    def record(kind: str, leg: str, case: str, path: Path, sents: list[list[str]]) -> None:
        write_lines(path, sents)
        rows.append({"kind": kind, "leg": leg, "case": case,
                     "path": str(path.relative_to(TSA)).replace("\\", "/"),
                     "sentences": len(sents), "words": sum(len(s) for s in sents)})
        print("  %-8s %-22s %5d 句" % (kind, case, len(sents)))

    # ---- 书 X：与训练完全同一套切句口径 ----
    x_txt = ROOT / "stegdetect_chen2011" / "_cache" / "books" / ("pg%d.txt" % X_GID)
    assert x_txt.exists(), "缓存里没有 pg%d.txt" % X_GID
    x = sentences_from_text(corpus.strip_gutenberg(
        x_txt.read_text(encoding="utf-8", errors="replace")))
    print("[X] pg%d 合规句 %d 条" % (X_GID, len(x)))

    record("clean", "clean", "X", OUT / "X" / "clean.txt", x)
    record("overwrite", "X", "X_overwrite_head", OUT / "X" / "overwrite_head.txt",
           overwrite(x, payload, "head"))
    record("overwrite", "X", "X_overwrite_mid", OUT / "X" / "overwrite_mid.txt",
           overwrite(x, payload, "mid"))

    # X 中真的进了 armB 训练集的那些句（交叉核对「载体确实见过」）
    stats = json.loads((ARM_B_DATA / "stats.json").read_text(encoding="utf-8"))
    extra = stats["extra"]
    assert extra["label"] == "pg%d" % X_GID, "armB 的额外来源不是 X：%s" % extra["label"]
    i0, k = extra["first_line"], extra["pairs"]
    seen = (ARM_B_DATA / "cover.txt").read_text(encoding="utf-8").split("\n")[i0:i0 + k]
    assert len(seen) == k, "cover.txt 行数对不上（%d vs %d）" % (len(seen), k)
    record("clean", "clean", "X_seen", OUT / "X" / "clean_seen.txt",
           [s.split(" ") for s in seen if s])
    print("     （占 X 的 %.1f%%）" % (100.0 * k / len(x)))

    # T-Lex 两变体（与 dracula 上的口径完全一致）
    b, ch, mpos = make_b87(x, sd, rng)
    record("tlex", "tlex_ctrl", "X_B87", OUT / "X" / "tlex_B87.txt", b)
    print("     B87 改动 %d 处（访问 %d 位）" % (ch, mpos))
    c, cch = make_c_dense(x, sd, rng)
    record("tlex", "tlex_ctrl", "X_C_dense", OUT / "X" / "tlex_C_dense.txt", c)
    print("     C_dense 改动 %d 处" % cch)

    # ---- base 上的同密度覆写：未见载体锚点 ----
    base = load_sentences((ROOT / "stego" / "carrier_base.html").read_text(
        encoding="utf-8", errors="replace"))
    record("overwrite", "base_dense", "base_dense_head",
           OUT / "base_dense" / "overwrite_head.txt", overwrite(base, payload, "head"))
    record("overwrite", "base_dense", "base_dense_mid",
           OUT / "base_dense" / "overwrite_mid.txt", overwrite(base, payload, "mid"))

    # ---- 并入既有 manifest（拒绝重复 leg/case）----
    mpath = OUT / "manifest.csv"
    old = list(csv.DictReader(mpath.open(encoding="utf-8"))) if mpath.exists() else []
    keys = {(r["leg"], r["case"]) for r in old}
    dup = [r for r in rows if (r["leg"], r["case"]) in keys]
    assert not dup, "manifest 重复项：%s" % [(r["leg"], r["case"]) for r in dup]
    fields = ["kind", "leg", "case", "path", "sentences", "words"]
    with mpath.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows([{k: r[k] for k in fields} for r in old + rows])

    print("\n新增 %d 行 → %s（原 %d 行）" % (len(rows), mpath, len(old)))


if __name__ == "__main__":
    main()
