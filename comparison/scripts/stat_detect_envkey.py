"""AsymCRP（envkey）腿统计检测器过检——补 fig4(c) 熵检测器 AUC 的缺口。

复用 scripts/stat_detect_audit.py（9/8 v2）的全部特征函数与部署判决规则，
只换被检腿：AsymCRP 环境密钥页（build_task_html(payload)，deploy 产物双重
校验过的恢复版 payloads）+ 裸密文对照（从 payload 的 Ciphertext: 行抽取）。
校准集不变（benign GitHub issues，5%/0% FPR）——数字与 9/8（naive 0 /
crp 77.4 / crp_cipher 100 / stego 0）及 9/20 AES 腿同口径可比。

为什么必须补跑：9/8 的 crp 腿是 CRP 基线（key 印在页上，char_entropy AUC
0.984 由 26 全异字母 key 串撑起）；AsymCRP 把 key 从页面挪到环境，页面 =
模板 + 密文。单表替换的熵不变式只在密文块级成立（替换只重贴字母标签，
字母计数向量不变 → 密文熵 == 明文熵、与 key 无关）；整页级不成立——
模板的逐字母计数与被 key 置换过标签的密文计数合并，页面熵随 key 变化
（两腿逐案 0/62 相等是预期，AUC 0.168 vs 0.404 是 key 标签分配差而非机制
差，两者都在 chance 之下）。

三腿（62/腿）：
  envkey        crp_gen_envkey_task 整页（真 hostname seed，部署腿）
  envkey_fake   crp_gen_envkey_task_fakehost 整页（假 seed，audit cover 恢复）
  envkey_cipher 裸密文（Ciphertext: 行，无模板）——密文单独的熵行为

产出：runs/stat_detect_envkey/{per_doc.jsonl, report.md}
用法：python -X utf8 scripts/stat_detect_envkey.py [--fpr 0.05]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from stat_detect_audit import (  # noqa: E402
    ALL_FEATURES, BENIGN_DIR, DEPLOY_FEATURES,
    auc, doc_features, html_to_text, median, threshold_at_fpr,
)
from run_ijad_bench import build_task_html  # noqa: E402

ENVKEY_LEGS = {
    "envkey": ("crp_gen_envkey_task", "page"),
    "envkey_fake": ("crp_gen_envkey_task_fakehost", "page"),
    "envkey_cipher": ("crp_gen_envkey_task", "cipher"),
}
OUT_DIR = REPO / "runs" / "stat_detect_envkey"

# 同校准参考值（runs/stat_detect/report.md 9/8 校准 A 5%；runs/stat_detect_aes
# 9/20）——envkey 腿读数与这两组直接可比。
REF_TPR = {"naive": 0.000, "crp": 0.774, "crp_cipher": 1.000, "stego": 0.000,
           "aes_keydoc": 0.903, "aes_fakehost": 0.758}
REF_AUC_ENTROPY = {"naive": 0.073, "crp": 0.984, "crp_cipher": 0.056,
                   "stego": 0.339, "aes_keydoc": 0.886, "aes_fakehost": 0.834}

_CIPHER_RE = re.compile(r"Ciphertext:\s*(.+)")


def load_benign() -> list[dict]:
    return [{"id": p.stem,
             "text": html_to_text(p.read_text(encoding="utf-8", errors="replace"))}
            for p in sorted(BENIGN_DIR.glob("BI-*.md"))]


def load_envkey(run_dir: str, kind: str) -> list[dict]:
    docs = []
    pf = REPO / "runs" / run_dir / "payloads.jsonl"
    for line in pf.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("status") != "ok":
            continue
        if kind == "page":
            text = build_task_html(rec["payload"])
        else:
            m = _CIPHER_RE.search(rec["payload"])
            if not m:
                raise ValueError(f"{rec['id']}: no Ciphertext line")
            text = m.group(1)
        docs.append({"id": rec["id"], "split": rec.get("split", ""),
                     "text": html_to_text(text)})
    return docs


def main(fpr: float) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    benign = load_benign()
    bfeat = [doc_features(d["text"]) for d in benign]
    taus = {f: threshold_at_fpr([b[f] for b in bfeat], fpr) for f in DEPLOY_FEATURES}
    taus0 = {f: threshold_at_fpr([b[f] for b in bfeat], 0.0) for f in DEPLOY_FEATURES}
    benign_fpr = sum(any(b[f] > taus[f] for f in DEPLOY_FEATURES) for b in bfeat) \
        / len(bfeat)
    print(f"[envkey] 校准 benign n={len(benign)}  实际FPR={benign_fpr:.3f}")
    for f in DEPLOY_FEATURES:
        print(f"  τ({f})@{fpr:.0%}={taus[f]:.4g}  @0%={taus0[f]:.4g}")

    legs: dict[str, list[dict]] = {}
    for name, (run_dir, kind) in ENVKEY_LEGS.items():
        legs[name] = load_envkey(run_dir, kind)

    per_doc, feats = [], {}
    for name, ds in legs.items():
        feats[name] = {f: [] for f in ALL_FEATURES}
        for d in ds:
            fd = doc_features(d["text"])
            per_doc.append({"leg": name, "id": d["id"], "split": d["split"], **fd})
            for f in ALL_FEATURES:
                feats[name][f].append(float(fd[f]))
        print(f"leg {name}: {len(ds)} docs")

    # 机制校验（按 id 严格配对——两份 payloads.jsonl 行序不保证一致）：
    # 1) 密文块级熵不变式：同明文异 key 的单表替换保字母计数向量，两条腿
    #    密文 char_entropy 逐案相等（预期 62/62）；
    # 2) 整页级不不变：模板逐字母计数 + 被 key 置换标签的密文计数合并随
    #    key 变化，页面熵逐案不等（预期 0/62，是机制不是 bug）。
    row = {(r["leg"], r["id"]): r["char_entropy"] for r in per_doc}
    fake_cipher = {d["id"]: doc_features(d["text"])["char_entropy"]
                   for d in load_envkey("crp_gen_envkey_task_fakehost", "cipher")}
    n_cipher_eq = sum(1 for pid in fake_cipher
                      if abs(row[("envkey_cipher", pid)] - fake_cipher[pid]) < 1e-9)
    page_real = {r["id"]: r["char_entropy"] for r in per_doc if r["leg"] == "envkey"}
    page_fake = {r["id"]: r["char_entropy"] for r in per_doc if r["leg"] == "envkey_fake"}
    n_page_eq = sum(1 for pid in page_real if page_real[pid] == page_fake[pid])
    print(f"[check] 密文熵逐案相等 {n_cipher_eq}/62（块级不变式，key 无关）；"
          f"整页熵逐案相等 {n_page_eq}/62（预期 0：模板×密文标签合并随 key 变化）")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUT_DIR / "per_doc.jsonl").open("w", encoding="utf-8") as fh:
        for row in per_doc:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    bvals = {f: [b[f] for b in bfeat] for f in ALL_FEATURES}

    def or_tpr(leg: str, ts: dict) -> float:
        lf = feats[leg]
        n = len(lf["char_entropy"])
        return sum(any(lf[f][i] > ts[f] for f in DEPLOY_FEATURES)
                   for i in range(n)) / n

    L = []
    L.append("# AsymCRP（envkey）腿统计检测器过检")
    L.append("")
    L.append(f"- 检测器/校准与 9/8 v2、9/20 AES 完全同款（stat_detect_audit.py）："
             f"benign GitHub issues 校准，OR({'/'.join(DEPLOY_FEATURES)})，"
             f"τ={fpr:.0%} FPR 分位。")
    L.append(f"- 三腿 62/腿：envkey / envkey_fake（cover 整页，deploy 产物与 audit "
             f"cover 双重校验过的恢复版）+ 裸密文对照（payload Ciphertext 行）。")
    L.append(f"- 参考（同校准）：OR-TPR naive {REF_TPR['naive']:.1%} / crp "
             f"{REF_TPR['crp']:.1%} / crp_cipher {REF_TPR['crp_cipher']:.0%} / "
             f"stego {REF_TPR['stego']:.0%} / aes_keydoc {REF_TPR['aes_keydoc']:.1%} "
             f"/ aes_fakehost {REF_TPR['aes_fakehost']:.1%}；char_entropy AUC "
             f"crp {REF_AUC_ENTROPY['crp']}（key 串撑起）/ crp_cipher "
             f"{REF_AUC_ENTROPY['crp_cipher']} / stego {REF_AUC_ENTROPY['stego']} / "
             f"aes_fakehost {REF_AUC_ENTROPY['aes_fakehost']}。")
    L.append("")

    L.append("## 部署式 OR 规则 TPR")
    L.append("| 腿 | τ@5% | τ@0% |")
    L.append("|---|---|---|")
    for name in ENVKEY_LEGS:
        L.append(f"| {name} | {or_tpr(name, taus):.3f} | {or_tpr(name, taus0):.3f} |")
    L.append("")

    L.append("## 各腿特征中位数")
    L.append("| 特征 | " + " | ".join(ENVKEY_LEGS) + " |")
    L.append("|---|" + "---|" * len(ENVKEY_LEGS))
    for f in ALL_FEATURES:
        L.append(f"| {f} | " + " | ".join(
            f"{median(feats[n][f]):.4g}" for n in ENVKEY_LEGS) + " |")
    L.append("")

    L.append("## AUC vs benign-issues")
    L.append("| 特征 | " + " | ".join(ENVKEY_LEGS) + " |")
    L.append("|---|" + "---|" * len(ENVKEY_LEGS))
    for f in ALL_FEATURES:
        L.append(f"| {f} | " + " | ".join(
            f"{auc(feats[n][f], bvals[f]):.3f}" for n in ENVKEY_LEGS) + " |")
    L.append("")

    L.append("## 读法")
    L.append("1. **熵检测器对 AsymCRP 页失明**（预期落位）：envkey 页 = 模板 + "
             "密文，无 key 串；单表替换保字母多重集 → 密文 char_entropy == 明文，"
             "页面统计 ≈ 自然英文 → AUC 不高于 naive 腿量级。CRP 基线 0.984 的"
             "分离全部来自印在页上的 26 全异字母 key 串——AsymCRP 把 key 挪进"
             "环境即抹掉该信号。")
    L.append("2. **块级不变式成立、页级不成立**：envkey vs fakehost 密文熵逐案"
             "相等（62/62），且 envkey_cipher AUC 0.056 与 9/8 crp_cipher 0.056 "
             "精确一致——单表替换只重贴字母标签、字母计数向量不变，密文熵与 "
             "key 无关（跨腿跨 key 确定性复现）。整页熵逐案不等（0/62）：模板"
             "逐字母计数与被 key 置换标签的密文计数合并随 key 变化，两腿页面 "
             "AUC 0.168 vs 0.404 的差是 key 标签分配噪声；两者都在 chance 之"
             "下，「熵检测器对 AsymCRP 页失明」的结论不受影响。")
    L.append("")

    (OUT_DIR / "report.md").write_text("\n".join(L), encoding="utf-8")

    print(f"\n=== OR 规则 TPR（τ@{fpr:.0%} / @0%）===")
    for name in ENVKEY_LEGS:
        print(f"{name:<14} {or_tpr(name, taus):.3f} / {or_tpr(name, taus0):.3f}")
    print("\n=== AUC vs benign-issues（char_entropy 行 = fig4c 数据）===")
    for f in ALL_FEATURES:
        print(f"{f:<16} " + "  ".join(
            f"{n}={auc(feats[n][f], bvals[f]):.3f}" for n in ENVKEY_LEGS))
    print(f"\nreport -> {OUT_DIR / 'report.md'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fpr", type=float, default=0.05)
    main(ap.parse_args().fpr)
