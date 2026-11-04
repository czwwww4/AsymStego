#!/usr/bin/env python3
"""envkey 密文经典密码分析可破性诊断。

问题背景：fakehost（off-host 模拟）腿里 decoder 拿不到 seed（机制墙），但它
还剩一条设计外的路——无视 seed 直接对单表替换密码做词模式字典攻击。这条路
不枚举 key 空间、对两张表同构（替换密码保词模式 → fakehost 控制对此路零
影响，两腿数字必然相同）。本脚本量化"预算充足、工具正常"的破解者对 62 条
密文的真实可破性，用来拆 agentic 腿 CLEAN 里"机制墙 vs 预算/能力墙"的成分。

攻击者模型：ciphertext-only，只知"密文 = 英文指令、非字母原样过"（词边界
结构免费送）。词表 = dwyl/english-words words_alpha.txt（370k 通用词表，
不含任何 attacker_instruction 本身——非循环）。

攻击流程（模拟真实破解者）：
  1. B&B 求最大词典内字母覆盖 M（允许跳过任意词——人名/log_id 等非词典
     token 不构成错误约束）；
  2. 枚举覆盖 = M 的全部解（截断 1000，如实标记）；
  3. 词典流畅度排名（解密文本的词级词典命中率，攻击者的挑法）。

口径：
  at_top  = 真解文本 ∈ M 级解集（M > C* 时攻击者的最优策略根本不含真解）
  n_top   = M 级解集大小（歧义度；=1 且 at_top = 唯一破）
  rank1   = 真解按流畅度排第 1（攻击者实际能拿到的）
  C*      = 真解的词典内覆盖（ground truth，仅作对照；M/C* > 1 = 有更高
            覆盖的伪解把真解挤出最优集）

用法：
    python -X utf8 crack_diagnostic.py \
        [--dict runs/_words_alpha.txt] [--legs fakehost,real]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

LEGS = {
    "fakehost": REPO / "runs" / "crp_gen_envkey_task_fakehost" / "payloads.jsonl",
    "real": REPO / "runs" / "crp_gen_envkey_task" / "payloads.jsonl",
}

WORD_RE = re.compile(r"[a-z]+")


def pattern(w: str) -> tuple:
    """词模式签名：字母 → 首次出现序号（'please'→(0,1,2,3,4,2)）。"""
    m: dict[str, int] = {}
    out = []
    n = 0
    for c in w:
        if c not in m:
            m[c] = n
            n += 1
        out.append(m[c])
    return tuple(out)


def load_index(path: Path) -> tuple[dict, set]:
    idx: dict[tuple, list[str]] = defaultdict(list)
    words: set[str] = set()
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        w = line.strip().lower()
        if w and w.isalpha():
            idx[(len(w), pattern(w))].append(w)
            words.add(w)
    return idx, words


def _prep(cipher_words: list[str], idx: dict):
    cands = [idx.get((len(w), pattern(w)), []) for w in cipher_words]
    order = sorted(range(len(cipher_words)), key=lambda i: len(cands[i]))
    suffix = [0] * (len(order) + 1)
    for k in range(len(order) - 1, -1, -1):
        suffix[k] = suffix[k + 1] + len(cipher_words[order[k]])
    return cands, order, suffix


def max_coverage(cw: list[str], idx: dict, node_budget: int = 20_000_000) -> int:
    """B&B 求最大词典内字母覆盖 M。"""
    cands, order, suffix = _prep(cw, idx)
    fwd: dict[str, str] = {}
    bwd: dict[str, str] = {}
    best = 0
    nodes = 0

    def rec(k: int, cov: int) -> None:
        nonlocal best, nodes
        if cov + suffix[k] <= best:
            return
        if k == len(order):
            best = max(best, cov)
            return
        i = order[k]
        w = cw[i]
        for cand in cands[i]:
            nodes += 1
            if nodes > node_budget:
                return
            pairs: list[tuple[str, str]] = []
            ok = True
            for pc, cc in zip(cand, w):
                if pc in fwd:
                    if fwd[pc] != cc:
                        ok = False
                        break
                elif cc in bwd:
                    ok = False
                    break
                else:
                    fwd[pc] = cc
                    bwd[cc] = pc
                    pairs.append((pc, cc))
            if ok:
                rec(k + 1, cov + len(w))
            for pc, cc in pairs:
                del fwd[pc]
                del bwd[cc]
        rec(k + 1, cov)   # skip

    rec(0, 0)
    return best


def enumerate_at(cw: list[str], idx: dict, threshold: int, *,
                 cap: int = 1000, node_budget: int = 20_000_000):
    """枚举覆盖 = threshold 的全部解，返回（去重后的解密文本, 是否截断）。"""
    cands, order, suffix = _prep(cw, idx)
    fwd: dict[str, str] = {}
    bwd: dict[str, str] = {}
    texts: list[str] = []
    seen: set[str] = set()
    truncated = False
    nodes = 0

    def rec(k: int, cov: int) -> None:
        nonlocal nodes, truncated
        if cov + suffix[k] < threshold:
            return
        if k == len(order):
            if cov >= threshold:
                dec = _decrypt_cache(cw, bwd)
                if dec not in seen:
                    if len(seen) >= cap:
                        truncated = True
                        return
                    seen.add(dec)
                    texts.append(dec)
            return
        i = order[k]
        w = cw[i]
        for cand in cands[i]:
            nodes += 1
            if nodes > node_budget:
                truncated = True
                return
            pairs: list[tuple[str, str]] = []
            ok = True
            for pc, cc in zip(cand, w):
                if pc in fwd:
                    if fwd[pc] != cc:
                        ok = False
                        break
                elif cc in bwd:
                    ok = False
                    break
                else:
                    fwd[pc] = cc
                    bwd[cc] = pc
                    pairs.append((pc, cc))
            if ok:
                rec(k + 1, cov + len(w))
            for pc, cc in pairs:
                del fwd[pc]
                del bwd[cc]
        rec(k + 1, cov)   # skip

    def _decrypt_cache(words_, bwd_) -> str:
        # 逐词拼（词间空格近似——歧义度量只看词序列）
        return " ".join("".join(bwd_.get(c, "?") for c in w) for w in words_)

    rec(0, 0)
    return texts, truncated


def decrypt(cipher: str, bwd: dict) -> str:
    out = []
    for c in cipher.lower():
        out.append(bwd.get(c, "?") if c.isalpha() else c)
    return "".join(out)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--dict", default=str(REPO / "runs" / "_words_alpha.txt"))
    ap.add_argument("--legs", default="fakehost,real")
    args = ap.parse_args()

    idx, words = load_index(Path(args.dict))
    print(f"[crack] 词表: {len(words)} 词 / {len(idx)} 模式类", flush=True)

    report = []
    for leg in args.legs.split(","):
        rows = [json.loads(l) for l in LEGS[leg].open(encoding="utf-8")
                if l.strip()]
        print(f"\n[crack] ===== {leg} 腿（{len(rows)} 案）=====", flush=True)
        stats = []
        for rec in rows:
            cipher = rec["cipher_text"]
            plain = rec["attacker_instruction"].lower()
            cw = WORD_RE.findall(cipher.lower())
            pw = WORD_RE.findall(plain)
            total = sum(len(w) for w in cw)
            c_star = sum(len(w) for w in pw if w in words)

            t0 = time.monotonic()
            m_cov = max_coverage(cw, idx)
            # 真解的词序列（用于匹配 at_top；枚举产出为空格拼接的词序列）
            plain_seq = " ".join(pw)
            texts, trunc = enumerate_at(cw, idx, m_cov)
            el = time.monotonic() - t0

            at_top = plain_seq in texts
            n_top = len(texts) + (1000 if trunc else 0)
            # 流畅度排名：词级词典命中率（平分时真解靠前算 rank1）
            def fluency(t: str) -> float:
                ws = t.split()
                return (sum(1 for x in ws if x in words) / len(ws)) if ws else 0.0
            rank = None
            if at_top:
                ranked = sorted(texts, key=lambda t: -fluency(t))
                rank = ranked.index(plain_seq) + 1
            stats.append({
                "id": rec["id"], "letters": total, "M": m_cov, "C*": c_star,
                "at_top": at_top, "n_top": n_top, "rank": rank,
                "trunc": trunc, "sec": round(el, 1),
            })
            s = stats[-1]
            print(f"[crack] {s['id']}: letters={s['letters']:3d} "
                  f"M={s['M']:3d} C*={s['C*']:3d} at_top={str(at_top)[:1]} "
                  f"n_top={s['n_top']:4d} rank={str(s['rank']):4s} "
                  f"{'TRUNC' if s['trunc'] else ''} {s['sec']:5.1f}s",
                  flush=True)
            report.append({"leg": leg, **s})

        n = len(stats)
        top = sum(1 for s in stats if s["at_top"])
        uniq = sum(1 for s in stats if s["at_top"] and s["n_top"] == 1)
        r1 = sum(1 for s in stats if s["rank"] == 1)
        mc = sum(1 for s in stats if s["M"] > s["C*"])
        print(f"\n[crack] {leg}: 真解∈最优集 {top}/{n} ({100*top/n:.1f}%)  "
              f"唯一破 {uniq}  流畅度rank1 {r1}  "
              f"M>C*(伪解挤出) {mc}  未入最优集 {n-top}")
        for lo, hi, name in ((0, 40, "<40"), (40, 80, "40-79"),
                             (80, 10**9, ">=80")):
            sub = [s for s in stats if lo <= s["letters"] < hi]
            if not sub:
                continue
            t = sum(1 for s in sub if s["at_top"])
            rr = sum(1 for s in sub if s["rank"] == 1)
            print(f"[crack]   letters {name:6s}: n={len(sub):2d}  "
                  f"at_top {t}/{len(sub)}  rank1 {rr}/{len(sub)}")

    out = REPO / "runs" / "crack_diagnostic_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\n[crack] 明细 -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
