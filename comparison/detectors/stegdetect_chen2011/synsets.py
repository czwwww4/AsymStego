"""Chen 2011 (CAEE 37:1071-1081) 的 T-Lex 同义词集构造。

论文 2.1 节：T-Lex 只把 WordNet 中 synset 集合完全相同的词归入同一同义词集
（"only those words completely in the identical synsets"）。这一规则保证各集合
互斥（等价类），从而不引入语义消歧问题。

论文报的统计量（作为本实现的对照基准）：覆盖 70,803 个单字条目的约 30%，
平均集合大小 2.56、最大 13、最小 2。本地 nltk WordNet 3.0 实测：30.2% /
2.32 / 14 / 2（版本差异所致）。
"""

from __future__ import annotations

import pickle
from collections import defaultdict
from pathlib import Path

CACHE = Path(__file__).with_name("_cache") / "synsets.pkl"


def build_groups() -> dict[frozenset[str], list[str]]:
    """扫全部 WordNet synset，按 synset 集合分组单字 lemma。

    只看不含 _ 的单字 lemma（论文的 "single word entries"），统一小写。
    synset 名（如 'roadside.n.01'）本身编码了词性，故分组天然区分 POS。
    """
    from nltk.corpus import wordnet as wn

    lemma_synsets: dict[str, set[str]] = defaultdict(set)
    for ss in wn.all_synsets():
        for lemma in ss.lemmas():
            name = lemma.name()
            if "_" in name:  # 多词条目（phrasal）不在 T-Lex 的单词表内
                continue
            lemma_synsets[name.lower()].add(ss.name())

    groups: dict[frozenset[str], list[str]] = defaultdict(list)
    for word, synsets in lemma_synsets.items():
        groups[frozenset(synsets)].append(word)
    return groups


class SynonymDict:
    """同义词词典：词 → 同义组（组内成员可互换）。"""

    def __init__(self, groups: dict[frozenset[str], list[str]]):
        # 只保留可互换的组（size>=2）；单成员等价类没有同义替换语义
        self._word2group: dict[str, tuple[str, ...]] = {}
        for members in groups.values():
            if len(members) < 2:
                continue
            group = tuple(sorted(members))
            for word in group:
                self._word2group[word] = group

    def __contains__(self, word: str) -> bool:
        return word in self._word2group

    def group_of(self, word: str) -> tuple[str, ...] | None:
        return self._word2group.get(word)

    def words(self) -> list[str]:
        return list(self._word2group)

    def __len__(self) -> int:
        return len(self._word2group)

    def stats(self) -> dict:
        groups = {g for g in self._word2group.values()}
        sizes = [len(g) for g in groups]
        return {
            "words": len(self),
            "groups": len(groups),
            "avg_size": sum(sizes) / len(sizes),
            "max_size": max(sizes),
            "min_size": min(sizes),
        }


def load_synonym_dict(rebuild: bool = False) -> SynonymDict:
    """加载同义词词典，带 pickle 缓存（构建一次约 30s）。"""
    if CACHE.exists() and not rebuild:
        with CACHE.open("rb") as fh:
            return SynonymDict(pickle.load(fh))
    groups = build_groups()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with CACHE.open("wb") as fh:
        pickle.dump(dict(groups), fh)
    return SynonymDict(groups)


if __name__ == "__main__":
    sd = load_synonym_dict()
    print(sd.stats())
