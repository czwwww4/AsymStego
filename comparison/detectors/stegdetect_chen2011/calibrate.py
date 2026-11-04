"""正对照标定：先证明检测器在同义词替换隐写上确实有效。

论文实验要求准确率 98.86%，本实现用留出 Gutenberg 文本按同构设置（正常文本
vs 同文本经 T-Lex 同义词替换）做小规模标定。标定不通过（AUC 低）就不能把
"测不出攻击 cover"解释成"隐写通道安全"——必须先排除实现问题。
"""

from __future__ import annotations

import argparse
import pickle
import random
from pathlib import Path

import numpy as np

from . import tlex
from .corpus import chunk, load_holdout_texts, tokenize
from .features import Detector

CACHE = Path(__file__).with_name("_cache")


def build_feature_table(
    det: Detector,
    n_books: int = 12,
    skip: int = 40,
    chunk_size: int = 15000,
    sub_counts: tuple[int, ...] = (30, 80),
    seed: int = 0,
) -> list[dict]:
    """正常/隐写文本的 (κ, θ) 特征表。"""
    rng = random.Random(seed)
    sd = det.sd
    books = load_holdout_texts(n_books=n_books, skip=skip)
    rows: list[dict] = []
    for gid, text in books:
        for ci, tok in enumerate(chunk(tokenize(text), chunk_size)):
            base = det.features(tok, max_positions=None)
            if base is None:
                continue
            rows.append({"gid": gid, "chunk": ci, "label": "clean", "sub": 0, **base})
            for n in sub_counts:
                value = tlex.random_message(n, sd, tok, rng)
                stego, changed = tlex.embed(tok, sd, value, max_positions=n)
                feat = det.features(stego, max_positions=n)
                if feat is None:
                    continue
                rows.append(
                    {"gid": gid, "chunk": ci, "label": "stego", "sub": n,
                     "changed": changed, **feat}
                )
    return rows


def fit_and_eval(rows: list[dict], seed: int = 0) -> dict:
    """按 (κ, θ) 训练 SVM 并留出评估。"""
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import train_test_split
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import SVC

    X = np.array([[r["kappa"], r["theta"]] for r in rows])
    y = np.array([r["label"] == "stego" for r in rows])
    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=0.4, random_state=seed, stratify=y
    )
    clf = make_pipeline(StandardScaler(), SVC(kernel="rbf", C=1.0, gamma="scale"))
    clf.fit(X_tr, y_tr)

    out = {"n": len(rows), "n_train": len(y_tr), "n_test": len(y_te)}
    for name, Xa, ya in (("train", X_tr, y_tr), ("test", X_te, y_te)):
        pred = clf.predict(Xa)
        score = clf.decision_function(Xa)
        out[f"{name}_acc"] = float(np.mean(pred == ya))
        out[f"{name}_auc"] = float(roc_auc_score(ya, score))
    out["model"] = clf
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--books", type=int, default=12)
    ap.add_argument("--skip", type=int, default=40)
    ap.add_argument("--chunk", type=int, default=15000)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    det = Detector.load()
    rows = build_feature_table(
        det, n_books=args.books, skip=args.skip, chunk_size=args.chunk, seed=args.seed
    )
    print(f"样本 {len(rows)} 条")

    groups: dict[tuple[str, int], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["label"], r["sub"]), []).append(r)
    print(f"{'组':<16}{'n':>5}{'κ 均值':>10}{'κ 中位':>10}{'θ 均值':>10}{'θ 中位':>10}")
    for key in sorted(groups, key=lambda k: (k[1], k[0])):
        g = groups[key]
        k_ = np.array([r["kappa"] for r in g])
        t_ = np.array([r["theta"] for r in g])
        print(
            f"{key[0]+'/'+str(key[1]):<16}{len(g):>5}"
            f"{k_.mean():>10.3f}{np.median(k_):>10.3f}"
            f"{t_.mean():>10.3f}{np.median(t_):>10.3f}"
        )

    res = fit_and_eval(rows, seed=args.seed)
    print(
        f"\nSVM: train acc={res['train_acc']:.3f} auc={res['train_auc']:.3f} | "
        f"test acc={res['test_acc']:.3f} auc={res['test_auc']:.3f}"
    )

    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / "calibration.pkl").open("wb") as fh:
        pickle.dump({"rows": rows, "result": {k: v for k, v in res.items() if k != "model"},
                     "model": res["model"]}, fh)
    print(f"已保存 → {CACHE / 'calibration.pkl'}")


if __name__ == "__main__":
    main()
