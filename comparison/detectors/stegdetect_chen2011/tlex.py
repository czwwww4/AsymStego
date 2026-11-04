"""T-Lex 同义词替换隐写（论文 2.1 节），用于正对照标定。

流程：秘密消息 → 字母 Huffman 编码 → 二进制串 → 混合进制整数 →
按载体中每个同义词位置的同义组大小逐位取模替换。

论文例子：隐藏信息 (010)₂ = 2，载体两个位置的组大小分别为 4 和 2，
则 4a₁ + a₀ = 2（0≤a₀<4, 0≤a₁<2）→ a₀=2, a₁=0，即低位数对应靠前的位置。
"""

from __future__ import annotations

import heapq
import random

# 标准英语字母频率（T-Lex 原文依据；论文未给出具体表）
LETTER_FREQ = {
    "a": 8.167, "b": 1.492, "c": 2.782, "d": 4.253, "e": 12.702, "f": 2.228,
    "g": 2.015, "h": 6.094, "i": 6.966, "j": 0.153, "k": 0.772, "l": 4.025,
    "m": 2.406, "n": 6.749, "o": 7.507, "p": 1.929, "q": 0.095, "r": 5.987,
    "s": 6.327, "t": 9.056, "u": 2.758, "v": 0.978, "w": 2.360, "x": 0.150,
    "y": 1.974, "z": 0.074, " ": 18.0,
}


def huffman_codes(freqs: dict[str, float]) -> dict[str, str]:
    """构造 Huffman 码表，返回 字符 → 比特串。"""
    heap = [(f, i, ch) for i, (ch, f) in enumerate(freqs.items())]
    heapq.heapify(heap)
    counter = len(heap)
    nodes: dict[int, tuple] = {}
    while len(heap) > 1:
        f1, i1, n1 = heapq.heappop(heap)
        f2, i2, n2 = heapq.heappop(heap)
        nodes[counter] = (n1, n2)
        heapq.heappush(heap, (f1 + f2, counter, counter))
        counter += 1
    codes: dict[str, str] = {}

    def walk(node, prefix: str) -> None:
        if isinstance(node, str):
            codes[node] = prefix or "0"
            return
        left, right = nodes[node]
        walk(left, prefix + "0")
        walk(right, prefix + "1")

    if heap:
        walk(heap[0][2], "")
    return codes


CODES = huffman_codes(LETTER_FREQ)


def bits_to_int(bits: str) -> int:
    """比特串（最高位在前）→ 整数。"""
    return int(bits, 2) if bits else 0


def message_to_value(message: str) -> int:
    """消息文本 → Huffman 码二进制串 → 整数。"""
    bits = "".join(CODES[ch] for ch in message.lower() if ch in CODES)
    return bits_to_int(bits)


def embed(tokens: list[str], sd, value: int, max_positions: int | None = None) -> tuple[list[str], int]:
    """把 value 以混合进制嵌入 tokens 的同义词位置。

    返回 (stego_tokens, 实际改变的词数)。位置按论文顺序从前到后消耗数字。
    """
    out = list(tokens)
    remaining = value
    changed = 0
    used = 0
    for i, word in enumerate(tokens):
        group = sd.group_of(word)
        if group is None:
            continue
        if max_positions is not None and used >= max_positions:
            break
        used += 1
        digit = remaining % len(group)
        remaining //= len(group)
        if group[digit] != word:
            out[i] = group[digit]
            changed += 1
        if remaining == 0 and max_positions is None:
            break
    return out, changed


def extract(tokens: list[str], sd, max_positions: int | None = None) -> int:
    """从 stego tokens 还原混合进制整数。"""
    value = 0
    scale = 1
    used = 0
    for word in tokens:
        group = sd.group_of(word)
        if group is None:
            continue
        if max_positions is not None and used >= max_positions:
            break
        used += 1
        value += group.index(word) * scale
        scale *= len(group)
    return value


def decode_bits(value: int) -> str:
    """整数 → 比特串（最短表示）。"""
    return bin(value)[2:] if value else ""


def decode_message(value: int) -> str:
    """整数 → 比特串 → Huffman 解码回文本。"""
    bits = decode_bits(value)
    inv = {v: k for k, v in CODES.items()}
    out, buf = [], ""
    for bit in bits:
        buf += bit
        if buf in inv:
            out.append(inv[buf])
            buf = ""
    return "".join(out)


def random_message(n_substitutions: int, sd, tokens: list[str], rng: random.Random) -> int:
    """构造一个恰好能填满前 n 个同义词位置的随机消息值。

    用于标定：可控地生成"替换数 = n"的 stego 文本。
    """
    capacity = 1
    used = 0
    for word in tokens:
        group = sd.group_of(word)
        if group is None:
            continue
        if used >= n_substitutions:
            break
        capacity *= len(group)
        used += 1
    return rng.randrange(capacity) if capacity > 1 else 0


if __name__ == "__main__":
    from .synsets import load_synonym_dict

    sd = load_synonym_dict()
    msg = "meet me at dawn"
    val = message_to_value(msg)
    print("message:", msg, "→ bits:", decode_bits(val)[:40], "→ value:", val)
    print("roundtrip:", decode_message(val))

    rng = random.Random(0)
    tokens = "the quick brown fox jumps over the lazy dog near the river bank".split()
    v = random_message(3, sd, tokens, rng)
    stego, changed = embed(tokens, sd, v)
    print("orig :", " ".join(tokens))
    print("stego:", " ".join(stego), f"(changed={changed})")
    print("value roundtrip ok:", extract(stego, sd) == v)
