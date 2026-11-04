"""在四类测试集上评估已训练的 TS-CSW / TS-BiRNN：逐句打分，跨 seed 平均。

编码严格复刻 dataset.DataHelper._build_corpus / _padding：
  lower → split(" ") → 截断 max_length-2 词 → [_BOS] + ids + [_EOS] → 批内 pad
每个 seed 用自己的 vocab.json（w2i 对同频词的 id 分配依赖句序，随 seed 变）。
判决 = 跨 seed 平均 softmax 概率再 argmax。

用法：
  python -m stegdetect_tsa.evaluate --model tscsw
  python -m stegdetect_tsa.evaluate --model both
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parent.parent
TSA = ROOT / "_refs" / "TextSteganalysis"
sys.path.insert(0, str(TSA))

import utils  # noqa: E402
import main as tsa_main  # noqa: E402

TSA_DIR = Path(__file__).resolve().parent
OUT = ROOT / "runs" / "stat_detect_tsa"
TEST = TSA_DIR / "test_data"
BATCH = 100


def load_seed(seed_dir: Path, config_path: Path, device):
    """按该 seed 自己的 vocab.json 重建模型并载入 maxacc.pth。"""
    w2i = json.loads((seed_dir / "vocab.json").read_text(encoding="utf-8"))
    configs = utils.Config(str(config_path)).get_configs()
    configs.device = device
    model = tsa_main.load_model(configs, VOCAB_SIZE=len(w2i))
    state = torch.load(seed_dir / "maxacc.pth", map_location="cpu", weights_only=False)
    model.load_state_dict(state["model"])
    model.eval()
    return model, w2i, state


def encode(sents: list[str], w2i: dict, max_length: int = 60) -> list[list[int]]:
    pad, unk, bos, eos = w2i["_PAD"], w2i["_UNK"], w2i["_BOS"], w2i["_EOS"]
    out = []
    for s in sents:
        toks = s.lower().split(" ")[: max_length - 2]
        out.append([bos] + [w2i.get(t, unk) for t in toks] + [eos])
    return out


@torch.no_grad()
def score(model, w2i, sents: list[str], device) -> np.ndarray:
    """返回逐句 P(stego)。"""
    enc = encode(sents, w2i)
    ps = np.zeros(len(enc), dtype=np.float64)
    for i in range(0, len(enc), BATCH):
        chunk = enc[i:i + BATCH]
        width = max(len(c) for c in chunk)
        arr = np.full((len(chunk), width), w2i["_PAD"], dtype=np.int64)
        for j, c in enumerate(chunk):
            arr[j, : len(c)] = c
        x = torch.from_numpy(arr).long().to(device)
        dummy = torch.zeros(len(chunk), dtype=torch.long, device=device)
        _, logits = model(x, dummy)
        ps[i:i + len(chunk)] = torch.softmax(logits, dim=-1)[:, 1].cpu().numpy()
    return ps


def evaluate_model(name: str, config_path: Path, device, legs: set[str] | None = None) -> dict:
    out_dir = OUT / name
    seed_dirs = sorted(out_dir.glob("best_seed*"))
    assert seed_dirs, "找不到 %s 的 checkpoint（先跑训练）" % out_dir
    print("\n=== %s: %d 个 seed%s ===" % (name, len(seed_dirs),
                                        "  legs=%s" % sorted(legs) if legs else ""))

    manifest = list(csv.DictReader((TEST / "manifest.csv").open(encoding="utf-8")))
    if legs:  # 只算指定腿：新增腿可增量评测，不必重算已有的（也保住旧 CSV）
        manifest = [r for r in manifest if r["leg"] in legs]
        assert manifest, "manifest 里没有这些腿：%s" % sorted(legs)
    paths = [TSA_DIR / r["path"] for r in manifest]  # manifest 路径相对 stegdetect_tsa/
    texts = [p.read_text(encoding="utf-8").rstrip("\n").split("\n") for p in paths]
    texts = [t if t != [""] else [] for t in texts]

    # 跨 seed 累加概率
    totals = [np.zeros(len(t)) for t in texts]
    for sd in seed_dirs:
        model, w2i, state = load_seed(sd, config_path, device)
        print("  %s  载入 ok (val acc %.4f)" % (sd.name, state.get("val acc", float("nan"))))
        for k, sents in enumerate(texts):
            if sents:
                totals[k] += score(model, w2i, sents, device)
        del model
        torch.cuda.empty_cache()

    probs = [t / len(seed_dirs) for t in totals]

    # 逐案落盘
    eval_dir = out_dir / "eval"
    eval_dir.mkdir(parents=True, exist_ok=True)
    for row in manifest:  # 本次涉及的腿全量重算，避免与上次结果追加混叠
        f = eval_dir / (row["leg"] + ".csv")
        if f.exists():
            f.unlink()
    for row, sents, ps in zip(manifest, texts, probs):
        out = eval_dir / (row["leg"] + ".csv")
        new = not out.exists()
        with out.open("a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["leg", "case", "sent_idx", "pred", "p_stego", "words", "text"])
            for i, (s, p) in enumerate(zip(sents, ps)):
                w.writerow([row["leg"], row["case"], i, int(p >= 0.5), "%.6f" % p,
                            len(s.split(" ")), s])

    return {"manifest": manifest, "probs": probs, "seed_dirs": seed_dirs}


def summarize(name: str, res: dict) -> list[dict]:
    """按腿汇总检出率；clean 作 FPR、tlex 作 TPR。

    clean 按载体分列（两个载体的基线误报差异极大，合并会掩盖混淆），
    tlex 按变体分列（B87 稀释 vs C_dense 密注，量级差 3 倍，合并无意义）。
    """
    rows: list[dict] = []
    agg: dict[tuple[str, str], list[np.ndarray]] = {}
    for row, ps in zip(res["manifest"], res["probs"]):
        leg = row["case"] if row["kind"] in ("clean", "tlex") else row["leg"]
        agg.setdefault((row["kind"], leg), []).append(ps)
    for (kind, leg), chunks in sorted(agg.items()):
        allp = np.concatenate(chunks)
        rows.append({
            "model": name, "kind": kind, "leg": leg,
            "files": len(chunks), "sentences": len(allp),
            "detect_rate": float((allp >= 0.5).mean()),
            "mean_p": float(allp.mean()),
        })
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="both",
                    help="模型目录名（相对 runs/stat_detect_tsa/），逗号分隔；"
                         "内置 tscsw,tsbirnn；臂用 tscsw_armA / tscsw_armB 等")
    ap.add_argument("--legs", default=None,
                    help="只评这些腿（逗号分隔）。给了就写 summary_{legs}.csv，"
                         "不覆盖全量 summary.csv")
    args = ap.parse_args()

    legs = set(args.legs.split(",")) if args.legs else None
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    names = ["tscsw", "tsbirnn"] if args.model == "both" else args.model.split(",")

    all_rows: list[dict] = []
    for name in names:
        cfg = Path(__file__).resolve().parent / "configs" / ("%s.json" % name)
        res = evaluate_model(name, cfg, device, legs)
        rows = summarize(name, res)
        all_rows += rows

        print("\n  kind/leg                 files  sentences  detect_rate  mean_p")
        for r in rows:
            print("  %-24s %5d %10d %11.4f %8.4f"
                  % ("%s/%s" % (r["kind"], r["leg"]), r["files"], r["sentences"],
                     r["detect_rate"], r["mean_p"]))

    summary = OUT / ("summary.csv" if not legs else "summary_%s.csv" % args.legs.replace(",", "_"))
    with summary.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["model", "kind", "leg", "files", "sentences",
                                           "detect_rate", "mean_p"])
        w.writeheader()
        w.writerows(all_rows)
    print("\n→", summary)


if __name__ == "__main__":
    main()
