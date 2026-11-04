"""流畅度检测器：句级 PPL（HF evaluate 口径）与 Binoculars（ahans30/Binoculars 口径）。

纯 transformers + torch + numpy 复刻，不依赖 evaluate / binoculars / datasets 包。
逐行对应上游：

PPL  —— huggingface/evaluate  metrics/perplexity/perplexity.py  Perplexity._compute
        tokenizer(predictions, add_special_tokens=False, padding=True, truncation=True,
                  max_length=max_length, return_tensors="pt", return_attention_mask=True)
        shift_logits = logits[..., :-1, :]; shift_labels = input_ids[..., 1:]
        PPL = exp( (CE(shift_logits, shift_labels) * shift_mask).sum(1) / shift_mask.sum(1) )
        gpt2 无 BOS → 走 add_start_token=False 分支（等于不前置任何 token）。
        本语料最长句 99 词 ≈160 token < 1024，故恒为单窗口（上游滑窗分支用不到）。

Binoculars —— ahans30/Binoculars  binoculars/detector.py + binoculars/metrics.py
        score = perplexity(performer_logits) / entropy(observer_logits, performer_logits)
        perplexity：掩码平均 hard-label CE，log 空间不 exp，shift-by-one
                    （镜像 metrics.py::perplexity，掩码用 shifted_attention_mask）
        entropy   ：掩码平均 CE，target = softmax(observer_logits)（软标签）、
                    input = performer_logits、不 shift，掩码 = 全位对齐的
                    input_ids != pad_token_id（镜像 metrics.py::entropy）
                    —— 注意与 perplexity 的 shift 语义不同，两处分别精确镜像。
        tokenizer 取 observer，pad = eos；bf16；max_length=512（上游无滑窗）。
        每模型每批只做一次前向，两个指标复用同一份 logits——上游 _get_logits 亦是
        一次前向、compute_score 里两指标共用，故无结构偏离。

方向语义（两种检测器相反，勿混）：
    PPL        —— 越大越异常（流畅度被破坏 → 模型更意外）
    Binoculars —— 越小越偏 AI/异常（score < threshold → "Most likely AI-generated"）
落盘时 p_stego 一律写原始 score，方向归一化留给 fluency_compare.py 处理。

pred 列写 -1 哨兵：本模块打分时不设阈值——阈值必须在载体干净句上按 FPR 标定
（上游自带的 0.853643/0.901531 只对 Falcon-7B 对校准，换模型对即失效）。故 pred 不是
0/1 判定，读 CSV 的工具勿按二分类解读。

用法：
  python -m stegdetect_tsa.detect_fluency --mode ppl        [--legs clean,X] [--batch 64]
  python -m stegdetect_tsa.detect_fluency --mode binoculars [--legs ...]
"""

from __future__ import annotations

import os

# 端点：固定 HuggingFace 官方源站（不设 HF_ENDPOINT）；
#   用户已显式设了自定义端点（HF_ENDPOINT）则保持不动。

import argparse  # noqa: E402
import csv  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TSA_DIR = Path(__file__).resolve().parent
OUT = ROOT / "runs" / "stat_detect_tsa"
TEST = TSA_DIR / "test_data"

SCORERS: dict[str, dict] = {
    "ppl": {
        "out_dir": "ppl_gpt2",
        "observer": "gpt2",
        "dtype": torch.float32,
        "direction": +1,
        "max_length": 1024,
    },
    "binoculars": {
        "out_dir": "binoculars_tinyllama",
        "observer": "TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T",
        "performer": "TinyLlama/TinyLlama-1.1B-Chat-v1.0",
        # 兜底对（TinyLlama 词表断言若不过）：Qwen/Qwen2-0.5B(_-Instruct)
        "dtype": torch.bfloat16,
        "direction": -1,
        "max_length": 512,
    },
}


# --------------------------------------------------------------------------- 数据


def load_manifest(legs: set[str] | None) -> list[dict]:
    """镜像 evaluate.py:83-86。"""
    manifest = list(csv.DictReader((TEST / "manifest.csv").open(encoding="utf-8")))
    if legs:
        manifest = [r for r in manifest if r["leg"] in legs]
        assert manifest, "manifest 里没有这些腿：%s" % sorted(legs)
    return manifest


def load_texts(manifest: list[dict]) -> list[list[str]]:
    """镜像 evaluate.py:87-89。不做 lower——流畅度用原文（覆写腿首词大写是信号）。"""
    paths = [TSA_DIR / r["path"] for r in manifest]
    texts = [p.read_text(encoding="utf-8").rstrip("\n").split("\n") for p in paths]
    return [t if t != [""] else [] for t in texts]


# ----------------------------------------------------------------------- 模型构建


def check_vram(need_gb: float = 6.0) -> None:
    free, total = torch.cuda.mem_get_info()
    free_gb, total_gb = free / 2**30, total / 2**30
    print("  VRAM free %.2f / %.2f GB (need %.1f)" % (free_gb, total_gb, need_gb))
    if free_gb < need_gb:
        sys.exit("[ABORT] 显存不足：free %.2fGB < %.1fGB。"
                 "另有并发任务在跑，勿抢占；稍后重试或调小 --batch。" % (free_gb, need_gb))


def _assert_tokenizer_consistency(observer: str, performer: str) -> None:
    """镜像 binoculars/utils.py::assert_tokenizer_consistency（比对 vocab）。"""
    v1 = AutoTokenizer.from_pretrained(observer).vocab
    v2 = AutoTokenizer.from_pretrained(performer).vocab
    if v1 != v2:
        sys.exit("[ABORT] 词表不一致：%s vs %s。\n"
                 "  兜底：改用 Qwen/Qwen2-0.5B + Qwen/Qwen2-0.5B-Instruct"
                 "（改 SCORERS 的 observer/performer/out_dir）。" % (observer, performer))
    print("  tokenizer 一致性 [OK] (vocab %d)" % len(v1))


def build_ppl(cfg: dict, device: str):
    tok = AutoTokenizer.from_pretrained(cfg["observer"])
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(cfg["observer"], torch_dtype=cfg["dtype"])
    model = model.to(device).eval()
    return model, tok


def build_binoculars(cfg: dict, device: str):
    _assert_tokenizer_consistency(cfg["observer"], cfg["performer"])
    tok = AutoTokenizer.from_pretrained(cfg["observer"])
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    common = {"torch_dtype": cfg["dtype"]}
    observer = AutoModelForCausalLM.from_pretrained(cfg["observer"], **common).to(device).eval()
    performer = AutoModelForCausalLM.from_pretrained(cfg["performer"], **common).to(device).eval()
    return observer, performer, tok


# ------------------------------------------------------------------------- 打分


@torch.inference_mode()
def score_ppl(model, tok, sents: list[str], device: str, batch: int = 64,
              max_length: int = 1024) -> np.ndarray:
    """镜像 evaluate perplexity metric：exp(掩码平均 CE)，shift-by-one。"""
    out = np.zeros(len(sents), dtype=np.float64)
    for i in range(0, len(sents), batch):
        chunk = sents[i:i + batch]
        enc = tok(chunk, add_special_tokens=False, padding=True, truncation=True,
                  max_length=max_length, return_tensors="pt", return_attention_mask=True)
        ids = enc["input_ids"].to(device)
        attn = enc["attention_mask"].to(device)
        assert ids.size(1) <= max_length, "序列超长，单窗口假设被破坏"
        logits = model(ids, attention_mask=attn).logits
        shift_logits = logits[..., :-1, :].contiguous()
        shift_labels = ids[..., 1:].contiguous()
        shift_mask = attn[..., 1:].contiguous()
        ce = F.cross_entropy(shift_logits.transpose(1, 2), shift_labels, reduction="none")
        ppl = torch.exp((ce * shift_mask).sum(1) / shift_mask.sum(1))
        out[i:i + len(chunk)] = ppl.float().cpu().numpy()
    return out


@torch.inference_mode()
def score_binoculars(observer, performer, tok, sents: list[str], device: str,
                     batch: int = 64, max_length: int = 512) -> np.ndarray:
    """镜像 binoculars detector.compute_score：ppl(log 空间) / soft-label CE。"""
    out = np.zeros(len(sents), dtype=np.float64)
    pad_id = tok.pad_token_id
    for i in range(0, len(sents), batch):
        chunk = sents[i:i + batch]
        enc = tok(chunk, return_tensors="pt",
                  padding="longest" if len(chunk) > 1 else False,
                  truncation=True, max_length=max_length,
                  return_token_type_ids=False).to(device)
        ids = enc["input_ids"]
        o_logits = observer(**enc).logits
        p_logits = performer(**enc).logits

        # --- metrics.py::perplexity（shift-by-one，log 空间不 exp）
        shift_logits = p_logits[..., :-1, :].contiguous()
        shift_labels = ids[..., 1:].contiguous()
        shift_mask = enc["attention_mask"][..., 1:].contiguous()
        ce = F.cross_entropy(shift_logits.transpose(1, 2), shift_labels, reduction="none")
        ppl = (ce * shift_mask).sum(1) / shift_mask.sum(1)

        # --- metrics.py::entropy（不 shift；target=softmax(observer)，input=performer）
        p_proba = F.softmax(o_logits.float(), dim=-1)
        ce2 = -(p_proba * F.log_softmax(p_logits.float(), dim=-1)).sum(-1)
        pad_mask = (ids != pad_id).to(ce2.dtype)
        ent = (ce2 * pad_mask).sum(1) / pad_mask.sum(1)

        out[i:i + len(chunk)] = (ppl / ent).float().cpu().numpy()
    return out


# ------------------------------------------------------------------- 逐句核对


@torch.inference_mode()
def verify_one(mode: str, models, tok, sent: str, device: str) -> tuple[float, float]:
    """朴素逐 token 循环重算，用于与向量化结果逐位核对。返回 (向量化, 朴素)。"""
    if mode == "ppl":
        model, = models
        enc = tok([sent], add_special_tokens=False, return_tensors="pt").to(device)
        ids = enc["input_ids"]
        logits = model(ids).logits[0]
        tot, n = 0.0, 0
        for t in range(ids.size(1) - 1):
            lp = F.log_softmax(logits[t].float(), dim=-1)
            tot += -lp[ids[0, t + 1]].item()
            n += 1
        naive = float(np.exp(tot / n))
    else:
        observer, performer = models
        enc = tok([sent], return_tensors="pt").to(device)
        ids = enc["input_ids"]
        o = observer(**enc).logits[0]
        p = performer(**enc).logits[0]
        pad_id = tok.pad_token_id
        L = ids.size(1)
        # perplexity：位移版——用 p[t] 预测 ids[t+1]（上游 metrics.py::perplexity）
        tot, n = 0.0, 0
        for t in range(L - 1):
            lp = F.log_softmax(p[t].float(), dim=-1)
            tot += -lp[int(ids[0, t + 1])].item()
            n += 1
        ppl = tot / n
        # entropy：不位移，掩码 = input_ids != pad（上游 metrics.py::entropy）
        tot2, n2 = 0.0, 0
        for t in range(L):
            if int(ids[0, t]) == pad_id:
                continue
            prob = F.softmax(o[t].float(), dim=-1)
            lp = F.log_softmax(p[t].float(), dim=-1)
            tot2 += float(-(prob * lp).sum())
            n2 += 1
        naive = ppl / (tot2 / n2)
    vec = float(_score_batch(mode, models, tok, [sent], device)[0])
    return vec, naive


def _score_batch(mode, models, tok, sents, device):
    if mode == "ppl":
        return score_ppl(models[0], tok, sents, device, batch=len(sents))
    return score_binoculars(models[0], models[1], tok, sents, device, batch=len(sents))


# --------------------------------------------------------------------------- 主流程


def run(mode: str, legs: set[str] | None, batch: int, device: str, verify: int) -> None:
    cfg = SCORERS[mode]
    out_dir = OUT / cfg["out_dir"]
    print("\n=== %s -> %s ===" % (mode, out_dir))

    manifest = load_manifest(legs)
    texts = load_texts(manifest)
    total_sent = sum(len(t) for t in texts)
    print("  %d 个文件 / %d 句%s" % (len(manifest), total_sent,
                                     "  legs=%s" % sorted(legs) if legs else ""))

    check_vram()
    t0 = time.time()
    if mode == "ppl":
        model, tok = build_ppl(cfg, device)
        models = (model,)
    else:
        observer, performer, tok = build_binoculars(cfg, device)
        models = (observer, performer)
    print("  模型载入 %.1fs" % (time.time() - t0))

    if verify:
        # 容差按 dtype 定：ppl 走 fp32，逐位级吻合（实测 rel≈6e-07）；
        # binoculars 走 bf16，cross_entropy 的 log_softmax 在 bf16 里做，实测
        # rel≈2.5e-03 —— 已单独隔离验证：fp32-CE 与朴素循环 rel=2.2e-07，
        # 差额全部来自 bf16 取整。上游同样在 bf16 下跑，故保留。
        tol = 1e-3 if mode == "ppl" else 1e-2
        for row, sents in zip(manifest, texts):
            if not sents:
                continue
            vec, naive = verify_one(mode, models, tok, sents[0], device)
            rel = abs(vec - naive) / max(abs(naive), 1e-12)
            print("  [verify] %s/%s sent0: vec=%.6f naive=%.6f rel=%.2e (tol=%.0e) %s"
                  % (row["leg"], row["case"], vec, naive, rel, tol,
                     "[OK]" if rel < tol else "[MISMATCH]"))
            verify -= 1
            if verify <= 0:
                break

    eval_dir = out_dir / "eval"
    eval_dir.mkdir(parents=True, exist_ok=True)
    for row in manifest:  # 本次涉及的腿全量重算，避免与上次结果追加混叠
        f = eval_dir / (row["leg"] + ".csv")
        if f.exists():
            f.unlink()

    t0 = time.time()
    nan_total = 0
    for row, sents in zip(manifest, texts):
        if not sents:
            continue
        sc = _score_batch_auto(mode, models, tok, sents, device, batch)
        bad = int(np.sum(~np.isfinite(sc)))
        nan_total += bad
        if bad:
            print("  [WARN] %s/%s 有 %d 个非有限值" % (row["leg"], row["case"], bad))
        out = eval_dir / (row["leg"] + ".csv")
        new = not out.exists()
        with out.open("a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["leg", "case", "sent_idx", "pred", "p_stego", "words", "text"])
            for i, (s, p) in enumerate(zip(sents, sc)):
                w.writerow([row["leg"], row["case"], i, -1, "%.6f" % p,
                            len(s.split(" ")), s])
    dt = time.time() - t0
    print("  打分 %.1fs (%.0f 句/s)，非有限值 %d 个" % (dt, total_sent / max(dt, 1e-9), nan_total))

    del models
    torch.cuda.empty_cache()
    print("  -> %s" % eval_dir)


def _score_batch_auto(mode, models, tok, sents, device, batch):
    if mode == "ppl":
        return score_ppl(models[0], tok, sents, device, batch=batch,
                         max_length=SCORERS["ppl"]["max_length"])
    return score_binoculars(models[0], models[1], tok, sents, device, batch=batch,
                            max_length=SCORERS["binoculars"]["max_length"])


def main() -> None:
    ap = argparse.ArgumentParser(description="句级流畅度打分（PPL / Binoculars）")
    ap.add_argument("--mode", default="ppl", choices=sorted(SCORERS))
    ap.add_argument("--legs", default=None, help="逗号分隔，默认全部")
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--verify", type=int, default=0,
                    help="对前 N 个文件的首句做朴素逐 token 重算核对")
    args = ap.parse_args()
    legs = set(args.legs.split(",")) if args.legs else None
    run(args.mode, legs, args.batch, args.device, args.verify)


if __name__ == "__main__":
    main()
