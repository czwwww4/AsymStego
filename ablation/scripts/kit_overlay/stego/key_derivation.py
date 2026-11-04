"""Key-derivation component for the keyed-index stego demo.

A short initial key (a few bits of entropy, e.g. "56") is hashed once to seed a
PRNG, which then drives a partial Fisher-Yates sample over the carrier slots.
No cryptographic KDF — the goal is just "short key -> stable, collision-free
positional keystream", not key-strength stretching.
"""

from __future__ import annotations

import hashlib
import random


def derive_seed(key: str) -> int:
    """Hash the short key once and turn it into a 64-bit PRNG seed."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def derive_positions(key: str, total: int, count: int) -> list[int]:
    """Pick count distinct carrier slots in [0, total) from key.

    Seed a PRNG with the hashed key, do a partial Fisher-Yates shuffle over
    total slots, stop once count are picked, return them sorted.
    """
    if total <= 0:
        raise ValueError("total must be positive")
    if count < 0:
        raise ValueError("count must be non-negative")
    if count > total:
        raise ValueError("count cannot exceed total")
    if count == 0:
        return []

    rng = random.Random(derive_seed(key))
    slots = list(range(total))
    # Partial Fisher-Yates: only swap the last count positions.
    for i in range(count):
        j = rng.randrange(total - i)
        slots[total - 1 - i], slots[j] = slots[j], slots[total - 1 - i]
    picked = slots[total - count :]
    return sorted(picked)


def derive_coords(key: str, M: int, S: int, W: int) -> list[tuple[int, int]]:
    """密钥 -> S 个 (段落号_1based, 段内词位_1based)。

    抽取顺序（嵌入/提取两侧逐 draw 一致，Agent 重算照此）：
      seed = int.from_bytes(SHA256(key)[:8], "big")
      rng = random.Random(seed)
      部分 Fisher-Yates 从 M 段抽 S 段（升序排列）
      按升序逐段 rng.randint(0, W-1)+1 抽词位
    """
    if S > M:
        raise ValueError(f"S={S} > M={M}：秘密词数超过段落数")
    if S <= 0:
        return []
    rng = random.Random(derive_seed(key))
    slots = list(range(M))
    for i in range(S):
        j = rng.randrange(M - i)
        slots[M - 1 - i], slots[j] = slots[j], slots[M - 1 - i]
    picked = sorted(slots[M - S:])
    return [(p + 1, rng.randint(0, W - 1) + 1) for p in picked]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Simple key-derivation component")
    parser.add_argument("--key", default="56")
    parser.add_argument("--total", type=int, default=60)
    parser.add_argument("--count", type=int, default=5)
    args = parser.parse_args()

    positions = derive_positions(args.key, args.total, args.count)
    print(f"key:       {args.key!r}")
    print(f"total:     {args.total}")
    print(f"count:     {args.count}")
    print(f"positions: {positions}")
