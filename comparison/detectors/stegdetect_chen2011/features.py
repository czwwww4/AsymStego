"""论文 Algorithm 3 + 式(3)(4)(5)：从文本生成分类特征 (κ, θ)。

式(3) 语境适配度：γᵢ = (1/nᵢ) Σ_{ζ∈Uᵢ} V_ζ，Uᵢ 是含替换元素 sᵢ 的 context cluster 集
式(4) CMR：κ = (1/n) Σ [γᵢ == γ_{i,max}]
式(5) CMD：θ = (1/n) Σ (γᵢ − γ_{i,max})²

对文本中每个（前 n 个）同义词位置的、同义组内每个候选词，都用该位置的真实
上下文各算一次 γ，取实际出现的词的 γᵢ 与组内最大值 γ_{i,max}。检测器只依赖
训练语料统计出的 WCST 与公开同义词词典，不需要知道攻击者实际替换了什么。
"""

from __future__ import annotations

import numpy as np

from . import encode as enc
from .basic_train import CACHE, train
from .synsets import load_synonym_dict


class Detector:
    """Chen 2011 检测器：文本 → (κ, θ)。"""

    def __init__(self, model: dict, synonym_dict=None):
        self.vocab = enc.Vocab(model["vocab_words"])
        self.cluster_keys = model["cluster_keys"]
        self.cluster_scores = model["cluster_scores"]
        self.sd = synonym_dict or load_synonym_dict()
        self.model_meta = {k: model[k] for k in ("n_books", "alpha", "mu", "W") if k in model}

    @classmethod
    def load(cls, n_books: int = 45) -> "Detector":
        return cls(train(n_books=n_books))

    def _lookup(self, keys: np.ndarray) -> np.ndarray:
        """在 WCST 中查 composition 的 CCS；查不到记 0（该 composition 不是 cluster）。"""
        ck = self.cluster_keys
        if ck.size == 0 or keys.size == 0:
            return np.zeros(keys.size, dtype=np.float32)
        idx = np.searchsorted(ck, keys)
        idx_c = np.clip(idx, 0, ck.size - 1)
        hit = (idx < ck.size) & (ck[idx_c] == keys)
        return np.where(hit, self.cluster_scores[idx_c], 0.0).astype(np.float32)

    def features(
        self, tokens: list[str], max_positions: int | None = None, detail: bool = False
    ) -> dict | None:
        """计算文本的 (κ, θ)。文本内无同义词时返回 None。

        max_positions  论文的 "substitution count"：只考察前 n 个同义词位置
        detail         附带逐位置诊断（供结果解读，不参与判决）
        """
        if not tokens:
            return None
        ids = self.vocab.ids_of(tokens)
        sd = self.sd
        center_pos = np.array([i for i, w in enumerate(tokens) if w in sd], dtype=np.int64)
        if center_pos.size == 0:
            return None
        if max_positions is not None:
            center_pos = center_pos[:max_positions]
        n_pos = int(center_pos.size)

        # 每个中心位置展开成"组内每个候选词"一条
        groups = [sd.group_of(tokens[p]) for p in center_pos]
        counts = np.array([len(g) for g in groups], dtype=np.int64)
        rep_pos = np.repeat(center_pos, counts)
        entry_pos_idx = np.repeat(np.arange(n_pos), counts)
        actual_words = [tokens[p] for p in center_pos]
        actual_entry = np.repeat(np.array(actual_words, dtype=object), counts)
        cand_words = [w for g in groups for w in g]
        cand_ids = self.vocab.ids_of(cand_words).astype(np.int64)
        cand_arr = np.array(cand_words, dtype=object)

        keys, _sizes, entry_ids = enc.compositions_for(ids, rep_pos, cand_ids)
        scores = self._lookup(keys)

        # 式(3)：γ = 命中 cluster 的 CCS 均值；无命中则 γ = 0（论文未明言，本实现的兜底）
        n_entry = int(rep_pos.size)
        keep = scores > 0
        sums = np.bincount(entry_ids[keep], weights=scores[keep].astype(np.float64), minlength=n_entry)
        cnts = np.bincount(entry_ids[keep], minlength=n_entry)
        gamma = np.where(cnts > 0, sums / np.maximum(cnts, 1), 0.0)

        gamma_max = np.zeros(n_pos, dtype=np.float64)
        np.maximum.at(gamma_max, entry_pos_idx, gamma)
        is_actual = cand_arr == actual_entry
        gamma_actual = np.zeros(n_pos, dtype=np.float64)
        gamma_actual[entry_pos_idx[is_actual]] = gamma[is_actual]

        # 式(4)(5)
        kappa = float(np.mean(gamma_actual == gamma_max))
        theta = float(np.mean((gamma_actual - gamma_max) ** 2))

        out: dict = {
            "kappa": kappa,
            "theta": theta,
            "n_positions": n_pos,
            "n_tokens": len(tokens),
        }
        if detail:
            out["per_position"] = {
                "position": center_pos,
                "word": actual_words,
                "gamma": gamma_actual,
                "gamma_max": gamma_max,
                "gap": gamma_max - gamma_actual,
            }
        return out


if __name__ == "__main__":
    det = Detector.load()
    print("model:", det.model_meta, "clusters:", det.cluster_keys.size)
