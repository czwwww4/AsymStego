"""context cluster（element composition）的编码与向量化生成。

论文 4.1 节 + Fig.1：composition ζ = {sᵢ} ∪ {c_{i,i_k}}，其中 {i_k} 是窗口内
绝对位置的子集（不是词集合）——Fig.1 的例子 ζ₀={sᵢ; c_{i,0}, c_{i,4}}、
ζ₁={sᵢ; c_{i,2}, c_{i,4}, c_{i,5}} 证实了这一点。窗口 2W=10，K≤3，故每个替换
元素位置产生 C(10,1)+C(10,2) = 55 个 composition。

编码把整个 composition 压进一个 int64，便于用 numpy 批量计数与二分查找：

    bit  0..17  s_id    （中心词，18 bit）
    bit 18..21  槽位 j₁
    bit 22..39  w₁      （j₁ 处的上下文词）
    bit 40..43  槽位 j₂  （K=2 时取哨兵 15）
    bit 44..61  w₂      （K=3 时为上下文词，否则 0）
"""

from __future__ import annotations

import numpy as np

W = 5  # 窗口半宽，论文实验取 2W = 10
N_CONTEXT = 2 * W  # 窗口内上下文词槽位数 = 10
SLOT_BITS = 4
SLOT_MAX = 15
SLOT_NONE = 15  # K=2 的哨兵槽位
WORD_BITS = 18
WORD_MASK = (1 << WORD_BITS) - 1
OOV_ID = WORD_MASK  # 未登录词统一 id；训练语料里不会出现，故频次恒为 0

_SHIFT_S = 0
_SHIFT_P1 = WORD_BITS
_SHIFT_W1 = _SHIFT_P1 + SLOT_BITS
_SHIFT_P2 = _SHIFT_W1 + WORD_BITS
_SHIFT_W2 = _SHIFT_P2 + SLOT_BITS

# 槽位 j → 相对中心词的偏移。j<W 左半窗，j>=W 右半窗；中心词自身不在窗口内。
OFFSETS = [j - W if j < W else j - W + 1 for j in range(N_CONTEXT)]

# 单槽位（K=2）与双槽位（K=3）的槽位组合
SINGLE_SLOTS = [(j,) for j in range(N_CONTEXT)]
PAIR_SLOTS = [(j, k) for j in range(N_CONTEXT) for k in range(j + 1, N_CONTEXT)]


class Vocab:
    """词 → id 映射。id 空间 18 bit，语料内词用 0..n-1，未登录词用 OOV_ID。"""

    def __init__(self, words: list[str]):
        self._w2i = {w: i for i, w in enumerate(words)}
        if len(self._w2i) > WORD_MASK:
            raise ValueError(f"词表 {len(self._w2i)} 超出 18 bit id 空间")
        self._i2w = list(words)

    def __len__(self) -> int:
        return len(self._i2w)

    def id_of(self, word: str) -> int:
        return self._w2i.get(word, OOV_ID)

    def word_of(self, wid: int) -> str | None:
        return self._i2w[wid] if wid < len(self._i2w) else None

    def ids_of(self, words: list[str]) -> np.ndarray:
        get = self._w2i.get
        return np.fromiter(
            (get(w, OOV_ID) for w in words), dtype=np.int32, count=len(words)
        )


def encode(s_id: np.ndarray, slots, ctx_ids: np.ndarray) -> np.ndarray:
    """把一组 composition 编码成 int64 数组。

    s_id    中心词 id，形状 (n,)（或标量广播）
    slots   槽位元组，长度 1（K=2）或 2（K=3）
    ctx_ids (n, len(slots)) 各槽位上的上下文词 id
    """
    s_id = np.asarray(s_id, dtype=np.int64)
    key = s_id << _SHIFT_S
    if len(slots) == 1:
        key |= (slots[0] << _SHIFT_P1) | (ctx_ids[:, 0].astype(np.int64) << _SHIFT_W1)
        key |= (SLOT_NONE << _SHIFT_P2)  # 哨兵：区别于任何 K=3 composition
    else:
        j, k = slots
        key |= (j << _SHIFT_P1) | (ctx_ids[:, 0].astype(np.int64) << _SHIFT_W1)
        key |= (k << _SHIFT_P2) | (ctx_ids[:, 1].astype(np.int64) << _SHIFT_W2)
    return key


def compositions_for(
    ids: np.ndarray, positions: np.ndarray, s_ids: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """给定中心位置与替换元素 id，生成全部 55 个 composition。

    ids        整篇文本的词 id 序列
    positions  中心位置（词序号）
    s_ids      每个中心位置上"假设的替换元素"词 id；检测时会对同义组内每个
               候选词各跑一遍，故允许与 ids[positions] 不同

    返回 (keys, sizes, entry_ids)：keys 为 int64，sizes 为 composition 大小 K，
    entry_ids 标明每个 key 来自第几个输入条目（供按条目聚合）。
    """
    n = len(ids)
    positions = np.asarray(positions, dtype=np.int64)
    s_ids = np.asarray(s_ids, dtype=np.int64)
    if positions.size == 0:
        empty = np.empty(0, dtype=np.int64)
        return empty, np.empty(0, dtype=np.int8), empty

    # 取窗口内各槽位的词 id；越界槽位标记为无效
    ctx = np.empty((positions.size, N_CONTEXT), dtype=np.int32)
    valid = np.empty((positions.size, N_CONTEXT), dtype=bool)
    for j, off in enumerate(OFFSETS):
        idx = positions + off
        ok = (idx >= 0) & (idx < n)
        ctx[:, j] = np.where(ok, ids[np.clip(idx, 0, n - 1)], OOV_ID)
        valid[:, j] = ok

    keys: list[np.ndarray] = []
    sizes: list[np.ndarray] = []
    entries: list[np.ndarray] = []

    # K = 2：中心词 + 1 个上下文词
    mask = valid.ravel()
    flat_s = np.repeat(s_ids, N_CONTEXT)[mask]
    flat_c = ctx.ravel()[mask]
    flat_e = np.repeat(np.arange(positions.size), N_CONTEXT)[mask]
    keys.append(encode(flat_s, (0,), flat_c.reshape(-1, 1)))
    sizes.append(np.full(flat_s.size, 2, dtype=np.int8))
    entries.append(flat_e)

    # K = 3：中心词 + 2 个上下文词（两槽位都必须有效）
    pair_idx = np.array(PAIR_SLOTS, dtype=np.int64)
    pair_valid = valid[:, pair_idx[:, 0]] & valid[:, pair_idx[:, 1]]
    for pi in range(len(PAIR_SLOTS)):
        ok = pair_valid[:, pi]
        if not ok.any():
            continue
        j, k = PAIR_SLOTS[pi]
        sub = ctx[ok][:, [j, k]]
        keys.append(encode(s_ids[ok], (j, k), sub))
        sizes.append(np.full(int(ok.sum()), 3, dtype=np.int8))
        entries.append(np.flatnonzero(ok))

    return np.concatenate(keys), np.concatenate(sizes), np.concatenate(entries)


def encode_all(ids: np.ndarray, is_center: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """为文本中所有中心词位置生成全部 55 个 composition（中心词即文本原词）。"""
    pos = np.flatnonzero(is_center)
    keys, sizes, _entries = compositions_for(ids, pos, ids[pos].astype(np.int64))
    return keys, sizes


def decode(keys: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """拆解 key → (s_id, p1, w1, p2, w2)。"""
    keys = np.asarray(keys, dtype=np.int64)
    s_id = (keys >> _SHIFT_S) & WORD_MASK
    p1 = (keys >> _SHIFT_P1) & SLOT_MAX
    w1 = (keys >> _SHIFT_W1) & WORD_MASK
    p2 = (keys >> _SHIFT_P2) & SLOT_MAX
    w2 = (keys >> _SHIFT_W2) & WORD_MASK
    return s_id, p1, w1, p2, w2
