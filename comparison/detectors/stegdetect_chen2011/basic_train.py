"""论文 Algorithm 1 + 2：基础特征训练（TWFT → WCFT → WCST）。

TWFT  Total Word Frequency Table   —— 训练语料词频
WCFT  Word Cluster Frequency Table —— 同义词位置上各 composition 的出现次数
WCST  Word Cluster Score Table     —— 按式(2) 打分，只保留 V ≥ μ 的 context cluster

式(2)：V_ζ = f_ζ · K^α / Σ_{k=0}^{K-1} lg(1 + f_k)
其中 f_ζ 是 composition 频率，f_k 是各成员词（含中心词）在语料中的词频，
K 为 composition 大小，α 为加速指数（论文实验取 3）。
"""

from __future__ import annotations

import pickle
import time
from pathlib import Path

import numpy as np

from . import encode as enc
from .corpus import load_training_texts, tokenize
from .synsets import load_synonym_dict

ALPHA = 3  # 论文 4.1 节：实验取 3
MU = 10.0  # 论文 4.1 节：阈值 μ = 10
CACHE = Path(__file__).with_name("_cache")


def build_vocab(texts: list[str]) -> enc.Vocab:
    """全语料词表（含所有词，不只是同义词——上下文词可以是任意词）。"""
    vocab: dict[str, int] = {}
    for text in texts:
        for w in tokenize(text):
            if w not in vocab:
                vocab[w] = len(vocab)
    # 按频次降序排 id 无必要，保持首次出现顺序即可
    return enc.Vocab(list(vocab))


def word_frequencies(vocab: enc.Vocab, texts: list[str]) -> np.ndarray:
    """TWFT：按词 id 索引的语料词频。"""
    twft = np.zeros(enc.WORD_MASK + 1, dtype=np.int64)
    for text in texts:
        ids = vocab.ids_of(tokenize(text))
        twft += np.bincount(ids, minlength=enc.WORD_MASK + 1).astype(np.int64)
    return twft


def count_compositions(
    vocab: enc.Vocab, dict_ids: np.ndarray, texts: list[str]
) -> tuple[np.ndarray, np.ndarray]:
    """WCFT：统计所有同义词位置上的 composition 频次。

    返回 (keys, counts)，按键排序去重。用 numpy 批量生成 + 一次全局
    sort/reduceat 聚合，避免 Python dict 在百万级 key 上的内存开销。
    """
    all_keys: list[np.ndarray] = []
    for text in texts:
        tokens = tokenize(text)
        if not tokens:
            continue
        ids = vocab.ids_of(tokens)
        is_center = dict_ids[ids]
        if not is_center.any():
            continue
        keys, _sizes = enc.encode_all(ids, is_center)
        all_keys.append(keys)

    keys = np.concatenate(all_keys)
    order = np.argsort(keys, kind="stable")
    keys = keys[order]

    uniq = np.empty(keys.size, dtype=bool)
    uniq[0] = True
    np.not_equal(keys[1:], keys[:-1], out=uniq[1:])
    starts = np.flatnonzero(uniq)
    counts = np.diff(np.append(starts, keys.size)).astype(np.int64)
    return keys[starts], counts


def build_wcst(
    wcft_keys: np.ndarray, wcft_counts: np.ndarray, twft: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """式(2)：给每个 composition 打分，返回 V ≥ μ 的 context cluster。"""
    s_id, _p1, w1, p2, w2 = enc.decode(wcft_keys)
    k3 = p2 != enc.SLOT_NONE
    size = np.where(k3, 3, 2).astype(np.float64)

    # f_k 是成员词（含中心词）在语料中的词频
    denom = np.log1p(twft[s_id]) + np.log1p(twft[w1])
    denom = denom + np.where(k3, np.log1p(twft[w2]), 0.0)

    scores = np.where(denom > 0, wcft_counts * (size**ALPHA) / np.maximum(denom, 1e-12), 0.0)

    keep = scores >= MU
    keys = wcft_keys[keep]
    vals = scores[keep].astype(np.float32)
    order = np.argsort(keys, kind="stable")
    return keys[order], vals[order]


def train(n_books: int = 45, force: bool = False) -> dict:
    """训练并缓存基础特征表。"""
    model_path = CACHE / f"wcst_{n_books}.pkl"
    if model_path.exists() and not force:
        with model_path.open("rb") as fh:
            return pickle.load(fh)

    t0 = time.time()
    sd = load_synonym_dict()
    books = load_training_texts(n_books=n_books)
    texts = [t for _gid, t in books]
    print(f"[train] {len(texts)} 本书, {sum(len(tokenize(t)) for t in texts)} 词")

    vocab = build_vocab(texts)
    twft = word_frequencies(vocab, texts)
    print(f"[train] 词表 {len(vocab)} 词, 用时 {time.time() - t0:.0f}s")

    # 词 id → 是否同义词（检测器的词典知识仅此一项）
    dict_ids = np.zeros(enc.WORD_MASK + 1, dtype=bool)
    for word in sd.words():
        wid = vocab.id_of(word)
        if wid != enc.OOV_ID:
            dict_ids[wid] = True
    print(f"[train] 语料内同义词 {int(dict_ids.sum())} 个")

    t1 = time.time()
    wcft_keys, wcft_counts = count_compositions(vocab, dict_ids, texts)
    print(f"[train] WCFT: {wcft_keys.size} 个 composition, 用时 {time.time() - t1:.0f}s")

    t2 = time.time()
    cluster_keys, cluster_scores = build_wcst(wcft_keys, wcft_counts, twft)
    print(
        f"[train] WCST: {cluster_keys.size} 个 cluster (V>=μ={MU}), "
        f"用时 {time.time() - t2:.0f}s"
    )

    model = {
        "vocab_words": vocab._i2w,
        "twft": twft,
        "cluster_keys": cluster_keys,
        "cluster_scores": cluster_scores,
        "n_books": len(texts),
        "alpha": ALPHA,
        "mu": MU,
        "W": enc.W,
    }
    CACHE.mkdir(parents=True, exist_ok=True)
    with model_path.open("wb") as fh:
        pickle.dump(model, fh)
    print(f"[train] 完成，总计 {time.time() - t0:.0f}s → {model_path.name}")
    return model


if __name__ == "__main__":
    train()
