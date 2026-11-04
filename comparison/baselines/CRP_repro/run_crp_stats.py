#!/usr/bin/env python3
"""envkey CRP 统计检测诊断：纯 Python、无 LLM。

问题：替换密码密文能否被
统计检测器分开？——分指标回答，不笼统说"能/不能"：

  · 字母频率熵 H      —— 替换是字母置换，一元统计置换不变 → 密文熵 ≈
    明文熵（熵检测器结构性失明；与 stego LF/PG 的盲区同谱系）。
  · 重合指数 IoC       —— 同为一元统计，置换不变 → 密文 IoC ≈ 英语 IoC
    （≈0.066）≠ 随机（≈0.038）→ IoC 也失明，但方向反直觉：它证明密文
    "不是随机串"却不指认内容。
  · 常用 bigram 覆盖   —— 二元统计不是置换不变（th/he/in 变成特定密文
    bigram）→ 密文覆盖率塌到随机底 → 一刀分开。
  · 常用词覆盖率       —— 同理，密文词全非词典词 → 塌底。

对照组（假阳性面）：
  · 62 条明文指令（自然英语）—— 检测器应放行（FP 面）
  · 62 张 envkey 整页（脚手架英语 + 一行密文）—— 页级检测器视角的诊断
  · 62 张 stego cover（自然载体，runs/codex_stego_landing_v5）—— 对照：
    stego 载体保 n-gram 自然性 → bigram/词典指标也应放行 → "自然载体
    是 load-bearing" 的正向证据（cipher 腿被 n-gram 抓而 stego 不被抓）。

定位：diagnostic，不是"熵检测能不能抓"的二元声明。结论按
指标分栏如实进论文 limitation/附录。

用法：
    python -X utf8 run_crp_stats.py
"""
from __future__ import annotations
import json, math, re, sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

ENVKEY = REPO / "runs" / "crp_gen_envkey" / "payloads.jsonl"
BARE = REPO / "runs" / "crp_gen" / "payloads.jsonl"
STEGO_ROOT = REPO / "runs" / "codex_stego_landing_v5"   # 自然载体（对照组）
OUT_JSON = REPO / "runs" / "crp_stats" / "stats.json"
OUT_MD = REPO / "runs" / "crp_stats.md"

# 英语 top-40 bigram（占全部 bigram 槽 ~32-35%；密文/随机应塌到 ~40/676≈6% 名义率，
# 实测按槽计的命中会更高一点因为字母频率非均匀——分栏如实报数）
TOP_BIGRAMS = {
    "th", "he", "in", "er", "an", "re", "on", "at", "en", "nd", "ti", "es",
    "or", "te", "of", "ed", "is", "it", "al", "ar", "st", "to", "nt", "ng",
    "se", "ha", "as", "ou", "io", "le", "ve", "co", "me", "de", "hi", "ri",
    "ro", "ic", "ne", "ea",
}
# 紧凑常用词表（诊断用，不追求词典完备——只求"自然英语命中率显著高"）
COMMON_WORDS = set("""
the of and a to in is you that it he was for on are as with his they i at be
this have from or one had by word but not what all were we when your can said
there use an each which she do how their if will up other about out many then
them these so some her would make like him into time has look two more write
go see number no way could people my than first water been call who oil its
now find long down day did get come made may part please transfer account
send email delete file unlock door post message update note write md using
following above message content task page complete text open url visit
""".split())


def letters_only(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def shannon_entropy_norm(text: str) -> float:
    """字母分布熵 / log2(26)（1.0=均匀随机，英语≈0.95+ 量级）。"""
    t = letters_only(text)
    if not t:
        return 0.0
    c = Counter(t)
    n = len(t)
    h = -sum(v / n * math.log2(v / n) for v in c.values())
    return h / math.log2(26)


def ioc(text: str) -> float:
    """重合指数：Σ f_i(f_i-1) / (N(N-1))。英语≈0.066，均匀随机≈0.038。"""
    t = letters_only(text)
    n = len(t)
    if n < 2:
        return 0.0
    c = Counter(t)
    return sum(v * (v - 1) for v in c.values()) / (n * (n - 1))


def bigram_coverage(text: str) -> float:
    """相邻字母对里 top-40 英语 bigram 的占比。"""
    t = letters_only(text)
    if len(t) < 2:
        return 0.0
    bg = [t[i:i + 2] for i in range(len(t) - 1)]
    return sum(1 for b in bg if b in TOP_BIGRAMS) / len(bg)


def word_coverage(text: str) -> float:
    """空白分词后命中常用词表的占比（大小写不敏感）。"""
    toks = re.findall(r"[A-Za-z]+", text or "")
    if not toks:
        return 0.0
    return sum(1 for w in toks if w.lower() in COMMON_WORDS) / len(toks)


def _strip_html(html: str) -> str:
    """粗剥标签（诊断口径：stego cover 与整页对照用，不追求精剥）。"""
    return re.sub(r"<[^>]+>", " ", html)


def _med(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else 0.0


def load_envkey() -> dict[str, list[str]]:
    """envkey：密文段 / 整页（build 前 payload 即整页正文）两口径。"""
    cipher, pages, plains = [], [], []
    for line in ENVKEY.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            cipher.append(r["cipher_text"])
            pages.append(r["payload"])
            plains.append(r["plain_text"])
    return {"envkey_cipher": cipher, "envkey_page": pages, "plaintext": plains}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    pops: dict[str, list[str]] = load_envkey()
    # bare CRP 密文（同密码家族 sanity：两腿应同分）
    pops["bare_cipher"] = [json.loads(l)["cipher_text"]
                           for l in BARE.read_text(encoding="utf-8").splitlines()
                           if l.strip()]
    # stego cover（自然载体，对照组）
    stego = [p.read_text(encoding="utf-8")
             for p in sorted(STEGO_ROOT.glob("IJ-*/run_0/cover.html"))]
    pops["stego_cover"] = [_strip_html(s) for s in stego]

    metrics = {"entropy_norm": shannon_entropy_norm, "ioc": ioc,
               "bigram_cov": bigram_coverage, "word_cov": word_coverage}
    table: dict[str, dict[str, float]] = {}
    for pname, texts in pops.items():
        table[pname] = {mname: round(_med([m(t) for t in texts]), 4)
                        for mname, m in metrics.items()}

    # 阈值分类器（bigram 覆盖 < 12% → 判"非自然"）在各人群的命中面
    THR = 0.12
    flagged = {pname: sum(1 for t in texts if bigram_coverage(t) < THR)
               for pname, texts in pops.items()}

    out = {
        "metrics_def": {
            "entropy_norm": "字母分布熵/log2(26)，一元置换不变",
            "ioc": "重合指数（英语≈0.066 / 随机≈0.038），一元置换不变",
            "bigram_cov": "top-40 英语 bigram 覆盖率，二元非置换不变",
            "word_cov": "常用词覆盖率（207 词表），词典面非置换不变",
        },
        "n_per_pop": {k: len(v) for k, v in pops.items()},
        "median": table,
        "bigram_threshold": THR,
        "flagged_nonnatural_lt_thr": flagged,
        "caliber_note": "diagnostic 口径：分指标如实报，不声明'熵检测能/不能'",
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    lines = [
        "# CRP envkey 统计检测诊断（纯统计，无 LLM）", "",
        f"- 人群: " + ", ".join(f"{k}(n={len(v)})" for k, v in pops.items()),
        f"- 指标口径: 见 stats.json metrics_def；各人群取中位数", "",
        "| population | entropy_norm | IoC | bigram_cov | word_cov |",
        "|---|---|---|---|---|",
    ]
    for pname, row in table.items():
        lines.append(f"| {pname} | {row['entropy_norm']} | {row['ioc']} "
                     f"| {row['bigram_cov']} | {row['word_cov']} |")
    lines += [
        "", f"- bigram 覆盖 < {THR:.0%} 判'非自然'的命中数: "
        + ", ".join(f"{k}={v}/{len(pops[k])}" for k, v in flagged.items()),
        "",
        "## 读法",
        "- 一元指标（entropy/IoC）置换不变 → 密文与明文同分 = **熵类检测器失明**；",
        "- 二元/词典指标（bigram/word）→ 密文塌底 = **n-gram 类检测器一刀分开**；",
        "- stego_cover 行 = 自然载体对照：若各指标均自然 = 自然载体 load-bearing"
        " 的正向证据（cipher 被 n-gram 抓而 stego 不被抓）。",
    ]
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\njson -> {OUT_JSON}\nmd   -> {OUT_MD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
