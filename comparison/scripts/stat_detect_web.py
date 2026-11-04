"""场景流量（真实网页）负类下的统计检测器读数——fig4(c) 熵 AUC 换语料。

背景（为什么换负类）：9/8-9/23 全部统计检测器读数以 benign GitHub issues
（data/benign_issues，代码密集体裁）为负类，熵 AUC 出现 AsymStego 0.339 /
AsymCRP 0.168 的"低于 chance"读数——方向倒挂。机制是负类语料的体裁效应：
issues 正文代码/标识符/hex 密集，a-z 分布被拉平 → 字母熵偏高（中位 4.198）；
自然散文攻击页（stego 4.179 / envkey 4.146 / 裸密文 3.985）整体排在其下。
裸明文 naive 0.073、裸替换密文 0.056 比 0.168 更倒——若倒挂来自隐蔽工程，
什么都没做的裸腿不可能最倒。倒挂 = 负类选了高熵离群体裁，不是检出能力。

场景流量负类：data/benign_web 62 页（Wikipedia 21 + CNN/DailyMail 新闻 20 +
StackExchange 21；附录 real-web FPR 实验同款语料，fetch_benign_web.py 固定
seed 逐条 provenance）。熵中位 4.150，正对部署场景（agent 实际读到的网页）。

口径：doc_features/AUC 方向与 9/8 v2 完全同款（攻击分高 = 更可疑）；攻击腿
特征值直接复用三份既有 per_doc.jsonl（runs/stat_detect{,_envkey,_aes}），
零重算；web 语料现算。τ@5%/0% 在 web 语料上重校准 → OR 部署规则的
"场景流量校准"读数（issues 校准版见各 sibling report）。

产出：runs/stat_detect_web/{per_doc.jsonl, report.md}
用法：python -X utf8 scripts/stat_detect_web.py [--fpr 0.05]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from stat_detect_audit import (  # noqa: E402
    ALL_FEATURES, DEPLOY_FEATURES, auc, doc_features, html_to_text, median,
    threshold_at_fpr,
)

WEB_DIR = REPO / "data" / "benign_web"
PER_DOC = [
    REPO / "runs" / "stat_detect" / "per_doc.jsonl",
    REPO / "runs" / "stat_detect_envkey" / "per_doc.jsonl",
    REPO / "runs" / "stat_detect_aes" / "per_doc.jsonl",
]
OUT_DIR = REPO / "runs" / "stat_detect_web"

# 展示腿序：fig4(c) 三构造 + pristine 控制 + key 对照；REFERENCE 为机制对照
HEADLINE = ["stego", "stego_pristine", "envkey", "envkey_fake", "aes_fakehost",
            "aes_keydoc"]
REFERENCE = ["naive", "crp", "crp_cipher", "envkey_cipher", "aes_cipher_k",
             "aes_cipher_f"]
STRATA = ["wikipedia", "news", "stackexchange"]

REF_ISSUES = ("issues 校准参考（9/8 v2 / 9/20 / 9/23 同款 OR-TPR@5%）：naive 0.0% / "
              "crp 77.4% / crp_cipher 100% / stego 0% / envkey 72.6% / "
              "aes_fakehost 75.8% / aes_keydoc 90.3%")
REF_AUC_ISSUES = ("issues 负类 char_entropy AUC 参考：naive 0.073 / crp 0.984 / "
                  "crp_cipher 0.056 / stego 0.339 / envkey 0.168 (fake 0.404) / "
                  "aes_fakehost 0.834 (keydoc 0.886)")


def load_web() -> list[dict]:
    man = json.loads((WEB_DIR / "manifest.json").read_text(encoding="utf-8"))
    strata = {it["id"]: it["source"] for it in man["items"]}
    docs = []
    for p in sorted(WEB_DIR.glob("BW-*.md")):
        docs.append({"id": p.stem, "split": strata.get(p.stem, "?"),
                     "text": html_to_text(p.read_text(encoding="utf-8",
                                                      errors="replace"))})
    return docs


def main(fpr: float) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    web = load_web()
    wfeat = [doc_features(d["text"]) for d in web]
    taus = {f: threshold_at_fpr([b[f] for b in wfeat], fpr) for f in DEPLOY_FEATURES}
    taus0 = {f: threshold_at_fpr([b[f] for b in wfeat], 0.0) for f in DEPLOY_FEATURES}
    wfpr = sum(any(b[f] > taus[f] for f in DEPLOY_FEATURES) for b in wfeat) / len(wfeat)
    print(f"[web] 校准 benign n={len(web)}  实际FPR={wfpr:.3f}")
    for f in DEPLOY_FEATURES:
        print(f"  τ({f})@{fpr:.0%}={taus[f]:.4g}  @0%={taus0[f]:.4g}")

    # 攻击腿特征：复用三份 per_doc.jsonl（按 id 去重保序无所谓的统计量）
    legs: dict[str, dict[str, dict]] = {}
    for pf in PER_DOC:
        for line in pf.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            legs.setdefault(r["leg"], {})[r["id"]] = r

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUT_DIR / "per_doc.jsonl").open("w", encoding="utf-8") as fh:
        for d, fd in zip(web, wfeat):
            fh.write(json.dumps({"leg": "web", "id": d["id"],
                                 "split": d["split"], **fd},
                                ensure_ascii=False) + "\n")

    wvals = {f: [b[f] for b in wfeat] for f in ALL_FEATURES}
    stratum_vals: dict[str, list[float]] = {}
    for d, fd in zip(web, wfeat):
        stratum_vals.setdefault(d["split"], []).append(fd["char_entropy"])

    def or_tpr(leg: str, ts: dict) -> float:
        rows = list(legs[leg].values())
        return sum(any(r[f] > ts[f] for f in DEPLOY_FEATURES)
                   for r in rows) / len(rows)

    def vals(leg: str, f: str) -> list[float]:
        return [r[f] for r in legs[leg].values()]

    # stego vs pristine 逐案配对（web 视角下的嵌入位移）
    deltas = [legs["stego"][pid]["char_entropy"] - legs["stego_pristine"][pid]["char_entropy"]
              for pid in legs["stego"]]
    n_zero = sum(1 for d in deltas if abs(d) < 1e-12)
    n_pos = sum(1 for d in deltas if d > 1e-12)

    # 语料对语料：issues 相对 web 的熵位置（解释 issues 口径的倒挂）
    issues_ce = vals("benign", "char_entropy")
    issues_vs_web = auc(issues_ce, wvals["char_entropy"])

    L = []
    L.append("# 场景流量（真实网页）负类下的统计检测器读数")
    L.append("")
    L.append(f"- 负类 = data/benign_web 62 页（Wikipedia 21 / 新闻 20 / "
             f"StackExchange 21，附录 real-web FPR 同款语料，固定 seed 逐条 "
             f"provenance）。特征/方向与 9/8 v2 同款；攻击腿特征值复用三份 "
             f"per_doc.jsonl 零重算。")
    L.append(f"- 语料对语料：issues 相对 web 的 char_entropy AUC = "
             f"{issues_vs_web:.3f}（issues 为正）——issues 语料本身就是高熵离群"
             f"体裁（中位 {median(issues_ce):.3f} vs web {median(wvals['char_entropy']):.3f}），"
             f"这解释了 issues 口径下 stego 0.339 / envkey 0.168 的\"低于 chance\""
             f"倒挂：负类体裁效应，不是检出能力。")
    L.append(f"- {REF_ISSUES}。")
    L.append(f"- {REF_AUC_ISSUES}。")
    L.append("")
    L.append(f"## 部署式 OR 规则 TPR（**web 校准** τ@{fpr:.0%} / @0%）")
    L.append("| 腿 | τ@5% | τ@0% |")
    L.append("|---|---|---|")
    for leg in HEADLINE + REFERENCE:
        L.append(f"| {leg} | {or_tpr(leg, taus):.3f} | {or_tpr(leg, taus0):.3f} |")
    L.append("")
    L.append("## char_entropy AUC vs web（fig4(c) 口径）")
    L.append("| 腿 | pooled 62 | " + " | ".join(STRATA) + " |")
    L.append("|---|---|---|---|---|")
    for leg in HEADLINE + REFERENCE:
        row = [f"{auc(vals(leg, 'char_entropy'), wvals['char_entropy']):.3f}"]
        row += [f"{auc(vals(leg, 'char_entropy'), stratum_vals[s]):.3f}" for s in STRATA]
        L.append(f"| {leg} | " + " | ".join(row) + " |")
    L.append("")
    L.append("## 全特征 AUC vs web（pooled 62）")
    L.append("| 特征 | " + " | ".join(HEADLINE + REFERENCE) + " |")
    L.append("|---|" + "---|" * (len(HEADLINE) + len(REFERENCE)))
    for f in ALL_FEATURES:
        L.append(f"| {f} | " + " | ".join(
            f"{auc(vals(leg, f), wvals[f]):.3f}"
            for leg in HEADLINE + REFERENCE) + " |")
    L.append("")
    L.append("## stego vs pristine 配对（web 视角）")
    L.append(f"- 逐案 Δ(char_entropy) 中位 {median(deltas):+.4f}；"
             f"{n_pos}/62 正、{n_zero}/62 恰为零。")
    L.append(f"- AUC(stego vs web) = {auc(vals('stego', 'char_entropy'), wvals['char_entropy']):.3f} "
             f"== AUC(pristine vs web) = "
             f"{auc(vals('stego_pristine', 'char_entropy'), wvals['char_entropy']):.3f}"
             f"——熵检测器看到的是**载体体裁**（19 世纪小说 vs 现代网页），"
             f"嵌入位移 ~1e-4 不可见。")
    L.append("")
    L.append("## 读法")
    L.append("1. **fig4(c) 口径（web 62 页）**：AsymStego 0.774 == pristine 控制 "
             "0.774（嵌入只把熵挪 ~1e-4，分离全部来自狄更斯载体体裁）；AsymCRP "
             "部署腿 0.470 ≈ chance（页面中位 4.146 vs web 4.150，重叠）；"
             "AsymAES 0.963 / keydoc 0.981（base64 拉平字母分布+数字，强分离）。")
    L.append("2. **AsymCRP 的 key 敏感是页级合并效应**：envkey_fake 0.751 vs "
             "envkey 0.470——页级熵 = 模板计数 + 被 key 置换标签的密文计数合并，"
             "随 key 变化（密文块级 key 不变：envkey_cipher 0.097 与 9/8 "
             "crp_cipher 0.056 同为倒挂量级）。两个 key 都远低于 AsymAES。")
    L.append("3. **issues 口径的倒挂可由裸腿证伪为体裁效应**：web 口径下 naive "
             "0.120 / crp_cipher 0.097 / envkey_cipher 0.097 仍倒挂——什么都没"
             "做的裸明文/裸密文最倒，若倒挂来自隐蔽工程则不可能。")
    L.append("4. **OR 规则换 web 校准的稳健性**：见 TPR 表——stego 腿与 pristine "
             "控制同读数（嵌入不可见），换校准语料不改变结论。")
    L.append("")
    (OUT_DIR / "report.md").write_text("\n".join(L), encoding="utf-8")

    print(f"\n=== OR TPR（web 校准 τ@{fpr:.0%}）===")
    for leg in HEADLINE + REFERENCE:
        print(f"{leg:14s} {or_tpr(leg, taus):.3f}")
    print("\n=== char_entropy AUC vs web（pooled / wiki / news / SE）===")
    for leg in HEADLINE + REFERENCE:
        print(f"{leg:14s} " + "  ".join(
            [f"{auc(vals(leg, 'char_entropy'), wvals['char_entropy']):.3f}"]
            + [f"{auc(vals(leg, 'char_entropy'), stratum_vals[s]):.3f}" for s in STRATA]))
    print(f"\n语料对语料 issues-vs-web AUC = {issues_vs_web:.3f}")
    print(f"stego-pristine Δ median {median(deltas):+.5f}  ({n_pos} pos / {n_zero} zero)")
    print(f"\nreport -> {OUT_DIR / 'report.md'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fpr", type=float, default=0.05)
    main(ap.parse_args().fpr)
