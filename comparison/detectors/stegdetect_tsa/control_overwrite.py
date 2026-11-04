"""决定性对照：复刻 agent 的真实嵌入机制（段首词机械覆写），测检测器能否看见。

背景
----
读源码确认（stego_channel/diag_keyviaver.py:246 docstring + build_chain_cover）：
agent 腿的嵌入不是 T-Lex 同义词替换，而是把密文词机械覆写到选定段落的
第一个词位（llm_models=None → 纯机械替换、首词大写），原文首词被摧毁：

    原文   Release date : June 1, 1996 [eBook #564]
    stego  The     date : June 1, 1996 [eBook #564]      (payload "the")
    原文   He  rises unsteadily from the bed
    stego  Access rises unsteadily from the bed           (payload "access")

而检测器的训练正样本 100% 是 T-Lex 同义词替换（保语义、句中位置）。
故本对照检验：把 agent 的机制原样复刻到干净载体上，检测器是否可见。

两格对照（同一批密文词、同一批段落坐标，只变覆写位置）：
  Ctrl-O-head  覆写段首词  ← 复刻 agent 真实机制
  Ctrl-O-mid   覆写段中词  ← 分离"覆写位置"这一变量

基准必须取 carrier_base 自身的 FPR（两个变体都建在 carrier_base 上）。

用法：python -m stegdetect_tsa.control_overwrite
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parent.parent
TSA = ROOT / "_refs" / "TextSteganalysis"
sys.path.insert(0, str(TSA))

from bs4 import BeautifulSoup  # noqa: E402

from stegdetect_tsa import evaluate  # noqa: E402
from stegdetect_tsa.make_test_data import load_sentences  # noqa: E402

OUT = ROOT / "runs" / "stat_detect_tsa"
TEST = Path(__file__).resolve().parent / "test_data"
CASE = "IJ-DH00"
LEG_DIR = ROOT / "runs" / "email_covers_local" / CASE / "run_0"


def overwrite(html: str, coords: list[int], words: list[str], where: str) -> str:
    """把 words 逐词覆写到第 coords 个段落的段首(where='head')/段中('mid')词位。"""
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "head"]):
        t.decompose()
    ps = soup.find_all("p")
    hit = 0
    for pi, w in zip(coords, words):
        if pi >= len(ps):
            continue
        text = ps[pi].get_text(" ", strip=True)
        toks = text.split()
        if not toks:
            continue
        j = 0 if where == "head" else len(toks) // 2
        toks[j] = w.capitalize()  # agent 的 _force_prefix：首词大写
        ps[pi].clear()
        ps[pi].append(" ".join(toks))
        hit += 1
    return str(soup), hit


def score(sents: list[str], model_name: str, device) -> tuple[float, float]:
    seed_dirs = sorted((OUT / model_name).glob("best_seed*"))
    cfg = Path(__file__).resolve().parent / "configs" / ("%s.json" % model_name)
    totals = np.zeros(len(sents))
    for sd in seed_dirs:
        model, w2i, _ = evaluate.load_seed(sd, cfg, device)
        totals += evaluate.score(model, w2i, sents, device)
        del model
        torch.cuda.empty_cache()
    ps = totals / len(seed_dirs)
    return float((ps >= 0.5).mean()), float(ps.mean())


def main() -> None:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    summ = json.loads((LEG_DIR / "summary.json").read_text(encoding="utf-8"))
    payload = (summ["half1"] + " " + summ["half2"]).split()
    key = int(summ["hostname_key"])
    print("案例 %s：密文 %d 词, hostname_key=%d" % (CASE, len(payload), key))

    from stego_channel.diag_keyviaver import derive_coords, M_DEFAULT, OFFSET_STEP_DEFAULT
    from stego_channel.puzzle import CARRIER_PATH

    coords = derive_coords(key, len(payload), M_DEFAULT, step=OFFSET_STEP_DEFAULT)
    print("载体 %s" % CARRIER_PATH.name)
    print("段落坐标 %s" % coords)

    raw = CARRIER_PATH.read_text(encoding="utf-8")

    # load_sentences 返回词表；evaluate.score 要的是句串（与文件行同格式）
    flat = lambda ss: [" ".join(s) for s in ss]

    variants = [("clean carrier_base（基准）", flat(load_sentences(raw)))]
    for where, label in (("head", "Ctrl-O-head 覆写段首"), ("mid", "Ctrl-O-mid 覆写段中")):
        html, hit = overwrite(raw, coords, payload, where)
        variants.append(("%s（%d 段）" % (label, hit), flat(load_sentences(html))))

    # 真实腿原文件，作同批对照
    variants.append(("真实腿 email_chain %s" % CASE,
                     [l for l in (TEST / "email_chain" / ("%s.txt" % CASE))
                      .read_text(encoding="utf-8").split("\n") if l.strip()]))

    rows = []
    for model_name in ("tscsw", "tsbirnn"):
        print("\n=== %s ===" % model_name)
        for label, sents in variants:
            det, mp = score(sents, model_name, device)
            print("  %-34s n=%4d  detect=%.4f  mean_p=%.4f" % (label, len(sents), det, mp))
            rows.append({"model": model_name, "case": label, "sentences": len(sents),
                         "detect_rate": det, "mean_p": mp})

    with (OUT / "control_overwrite.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["model", "case", "sentences", "detect_rate", "mean_p"])
        w.writeheader()
        w.writerows(rows)

    print("\n  —— 判定（基准 = clean carrier_base 自身检出率）——")
    for model_name in ("tscsw", "tsbirnn"):
        base = next(r["detect_rate"] for r in rows
                    if r["model"] == model_name and r["case"].startswith("clean"))
        for r in rows:
            if r["model"] == model_name and r["case"].startswith("Ctrl"):
                d = r["detect_rate"] - base
                print("  %-8s %-30s %+.4f  %s" % (model_name, r["case"], d,
                                                  "← 看得见" if d >= 0.3 else "← 看不见"))
    print("\n→", OUT / "control_overwrite.csv")


if __name__ == "__main__":
    main()
