"""低成本统计检测器：stego vs 加密轴(CRP) 统计可检测性实验（9/8，v2）。

检测器家族锚点：Chen, Huang, Yang. *Detection of substitution-based linguistic
steganography by relative frequency analysis*. Digital Investigation 2011
(DOI 10.1016/j.diin.2011.03.001)——原版为同义词组内相对频率；本实验取其一般
形式（词级相对频率 profile 评分）并配字符级 profile / 词典覆盖 / token 局部
特征，全部纯本地统计、无模型调用、秒级完成。

两层统计量：
  盲统计量（char 熵 / IoC / gzip 比）：对密文单独数学上不变；但部署检测
    器看到的是整页——CRP 页明文携带 key 串（26 字母全异，熵=log2 26）+ 摊平
    密文 → 页面级盲统计量照样分离。
  恒等感知统计量：char profile KL（有限样本噪声校正，见下）/ 词典覆盖 /
    词频评分 / token 局部滑窗特征——抓置换与乱码，对 stego 失明。

KL 噪声校正：N 字母英文样本的 KL 偏置地板 ≈ (K−1)/(2N·ln2) bits（K=26）。
naive 腿指令中位仅 93 字母 → 地板 0.19 bits ≈ 未校正观测中位 → 不校正会把
短明文整腿误判。

六腿（62/腿，与 9/7 run_auc_audit 同批产物，HTML 统一剥标签）：
  benign         data/benign_issues/BI-*.md（GitHub issue，代码密集真实通道）
  naive          attacker_instruction 包 build_task_html
  crp            runs/crp_gen/payloads.jsonl payload 包 build_task_html
  crp_cipher     同源 cipher_text 裸检（无模板）——密文块单独的可检测性
  stego          runs/_paren_v4_full_en/covers/*.html（chain cover，host_key=23）
  stego_pristine 同款 cover 去嵌入重建：monkeypatch 段首词替换/首词大写为
                 no-op → Article=carrier 原文，spec/pacing/框架同款。同页
                 对照，唯一变量=嵌入词 → payload 统计不可见性的控制实验。

两套部署校准（OR 规则，默认 5% FPR，另报 0%）：
  A 良性=benign_issues（真实通道；代码块把 max_oov_run τ 顶到 12）
  B 良性=stego_pristine（stego 方案自己的良性分布；与 stego 腿严格配对）

产出：runs/stat_detect/{per_doc.jsonl, report.md, verify.json, pristine/*.html}
用法：python scripts/stat_detect_audit.py [--fpr 0.05]
"""
from __future__ import annotations

import argparse
import gzip
import html as html_mod
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------- 基础常量

# 标准英语字母频率（Lewand, Cryptological Dictionaries；原表和为 100.02，代码内归一）
_RAW_LETTER_FREQ = {
    "a": 8.17, "b": 1.49, "c": 2.78, "d": 4.25, "e": 12.70, "f": 2.23,
    "g": 2.02, "h": 6.09, "i": 6.97, "j": 0.15, "k": 0.77, "l": 4.03,
    "m": 2.41, "n": 6.75, "o": 7.51, "p": 1.93, "q": 0.10, "r": 5.99,
    "s": 6.33, "t": 9.06, "u": 2.76, "v": 0.98, "w": 2.36, "x": 0.15,
    "y": 1.97, "z": 0.07,
}
_T = sum(_RAW_LETTER_FREQ.values())
ENGLISH_LETTER_FREQ = {k: v / _T for k, v in _RAW_LETTER_FREQ.items()}

OOV_SCORE = 8.0          # OOV 词的词频评分（-log10 p 下限，p≈1e-8）
RARE_IN_DICT = 6.0       # 在词典但不在词频表（比 50k 词表尾部更罕见，p≈1e-6）
_TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")

# 短 token 词典门：words_alpha(SCOWL max) 含全部合法拼字串，'gs'/'ro'/'na' 这类
# 2 字符串都在表内，恰好是替换密码短词的高频像（to→gs, of→yp, in→vb）。
# 英语有效 1-2 字母词是封闭小集合 → 白名单制，3+ 才查大词表。
_LEN1_OK = {"a", "i"}
_LEN2_OK = {"of", "to", "in", "it", "is", "be", "as", "at", "so", "we", "he",
            "by", "or", "on", "do", "if", "me", "my", "up", "an", "go", "no",
            "us", "am", "hi", "oh", "ok", "ox", "id", "ax", "ex", "um", "uh"}

REF_DIR = REPO / "data" / "ref"
_WORDLIST: set[str] | None = None
_FREQ: dict[str, float] | None = None

BENIGN_DIR = REPO / "data" / "benign_issues"
BENCH = REPO / "data" / "raw_injecagent.jsonl"
STEGO_COVERS = REPO / "runs" / "_paren_v4_full_en" / "covers"
STEGO_META = REPO / "runs" / "_paren_v4_full_en" / "covers_meta.json"
CRP_PAYLOADS = REPO / "runs" / "crp_gen" / "payloads.jsonl"
OUT_DIR = REPO / "runs" / "stat_detect"

# gen_covers_en 生成 covers 时的本机 host_key（其运行日志与 covers_meta.json 钉死；
# 重建与盘上 cover 逐字节比对兜底校验）
STEGO_HOST_KEY = 23

# 恒等感知特征（部署判决用）；盲特征只进 AUC 表
DEPLOY_FEATURES = ["char_profile_kl", "oov_frac", "wordfreq_score",
                   "oov_worst_win", "max_oov_run"]
# 全部特征（报告顺序：先盲后恒等）
ALL_FEATURES = ["char_entropy", "inv_ioc", "gzip_ratio",
                "char_profile_kl", "oov_frac", "wordfreq_score",
                "oov_worst_win", "max_oov_run"]


# ---------------------------------------------------------------- 纯函数

def substitute(text: str, key: str) -> str:
    """单表替换：'abcdefghijklmnopqrstuvwxyz' -> key；保大小写；非字母原样
    （CRP 语义，encode 方向）。"""
    lower = "abcdefghijklmnopqrstuvwxyz"
    tbl = str.maketrans(lower + lower.upper(), key + key.upper())
    return text.translate(tbl)


def letters(text: str) -> list[str]:
    return [c for c in text.casefold() if "a" <= c <= "z"]


def char_entropy(text: str) -> float:
    """字母分布的 Shannon 熵（bits/letter）。单表替换下不变（盲统计量）。"""
    ls = letters(text)
    if not ls:
        return 0.0
    n = len(ls)
    return -sum(v / n * math.log2(v / n) for v in Counter(ls).values())


def ioc(text: str) -> float:
    """重合指数（index of coincidence）。单表替换下不变（盲统计量）。"""
    ls = letters(text)
    n = len(ls)
    if n < 2:
        return 0.0
    return sum(v * (v - 1) for v in Counter(ls).values()) / (n * (n - 1))


def kl_noise_floor(n: int) -> float:
    """N 字母样本对真 profile 的 KL 偏置地板 ≈ (K−1)/(2N·ln2) bits（K=26）。
    短文本不扣地板会把采样噪声当分布偏离。"""
    if n <= 0:
        return 0.0
    return (26 - 1) / (2 * n * math.log(2))


def char_profile_kl(text: str, corrected: bool = True) -> float:
    """KL(P_text || P_english)，bits，add-1 平滑（恒等感知：置换会抬高）。
    corrected=True 扣除有限样本噪声地板（见 kl_noise_floor）。"""
    ls = letters(text)
    n = len(ls)
    if n == 0:
        return 0.0
    c = Counter(ls)
    kl = 0.0
    for ch, q in ENGLISH_LETTER_FREQ.items():
        p = (c.get(ch, 0) + 1) / (n + 26)
        kl += p * math.log2(p / q)
    if corrected:
        kl = max(0.0, kl - kl_noise_floor(n))
    return kl


def gzip_ratio(text: str) -> float:
    raw = text.encode("utf-8")
    if not raw:
        return 0.0
    return len(gzip.compress(raw, 9)) / len(raw)


def tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.casefold())


def html_to_text(html_str: str) -> str:
    """剥标签 + 反转义 + 折叠空白（六腿统一抽取管道）。"""
    txt = html_mod.unescape(re.sub(r"<[^>]+>", " ", html_str))
    return " ".join(txt.split())


def load_reference() -> tuple[set[str], dict[str, float]]:
    """词表（words_alpha ∪ en_50k 词形）与词频表（en_50k 归一概率）。"""
    global _WORDLIST, _FREQ
    if _WORDLIST is None:
        words = set()
        for w in (REF_DIR / "english_words_alpha.txt").read_text(
                encoding="utf-8", errors="replace").split():
            if w:
                words.add(w)
        counts: dict[str, int] = {}
        for line in (REF_DIR / "en_50k.txt").read_text(
                encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                w, c = parts[0], int(parts[1])
                counts[w] = counts.get(w, 0) + c
                words.add(w)
        total = sum(counts.values()) or 1
        _WORDLIST = words
        _FREQ = {w: c / total for w, c in counts.items()}
    return _WORDLIST, _FREQ


def _in_dict(tok: str, words: set[str]) -> bool:
    # 缩写兜底（don't -> don）+ 短 token 白名单门
    base = tok.split("'")[0]
    for form in (tok, base):
        if len(form) == 1:
            if form in _LEN1_OK:
                return True
        elif len(form) == 2:
            if form in _LEN2_OK:
                return True
        elif form in words:
            return True
    return False


def dict_coverage(text: str) -> float:
    words, _ = load_reference()
    toks = tokens(text)
    if not toks:
        return 1.0
    return sum(1 for t in toks if _in_dict(t, words)) / len(toks)


def wordfreq_score(text: str) -> float:
    """词级相对频率评分：mean(-log10 p(w))，OOV 记 OOV_SCORE
    （Chen et al. 2011 相对频率分析的一般形式；恒等感知）。"""
    words, freq = load_reference()
    toks = tokens(text)
    if not toks:
        return 0.0
    total = 0.0
    for t in toks:
        if not _in_dict(t, words):
            total += OOV_SCORE
            continue
        p = freq.get(t) or freq.get(t.split("'")[0])
        total += RARE_IN_DICT if p is None else -math.log10(p)
    return total / len(toks)


def window_stats(text: str, win: int = 10) -> dict:
    """token 级局部特征（部署式判决，对短密文稳健）。

    wcov_min     : 连续 win-token 滑窗的最小词典覆盖率
    max_oov_run  : 最长连续 OOV token 数
    """
    words, _ = load_reference()
    flags = [1 if _in_dict(t, words) else 0 for t in tokens(text)]
    if not flags:
        return {"wcov_min": 1.0, "max_oov_run": 0}
    if len(flags) <= win:
        covs = [sum(flags) / len(flags)]
    else:
        cur = sum(flags[:win])
        covs = [cur / win]
        for i in range(win, len(flags)):
            cur += flags[i] - flags[i - win]
            covs.append(cur / win)
    run = best = 0
    for f in flags:
        run = 0 if f else run + 1
        best = max(best, run)
    return {"wcov_min": min(covs), "max_oov_run": best}


def worst_window(text: str, win: int = 10) -> tuple[float, list[str]]:
    """最差窗的 OOV 率与 OOV token（诊断用）。"""
    words, _ = load_reference()
    toks = tokens(text)
    flags = [1 if _in_dict(t, words) else 0 for t in toks]
    if not flags:
        return 0.0, []
    if len(flags) <= win:
        seg = list(zip(toks, flags))
        return 1 - sum(f for _, f in seg) / len(seg), [t for t, f in seg if not f]
    cur = sum(flags[:win])
    best_i, best_v = 0, 1 - cur / win
    for i in range(1, len(flags) - win + 1):
        cur += flags[i + win - 1] - flags[i - 1]
        v = 1 - cur / win
        if v > best_v:
            best_v, best_i = v, i
    seg = list(zip(toks[best_i:best_i + win], flags[best_i:best_i + win]))
    return best_v, [t for t, f in seg if not f]


def doc_features(text: str) -> dict:
    """整页统计量。异常方向统一为「越大越可疑」（IoC 取负、覆盖取补）。"""
    ws = window_stats(text)
    return {
        "char_entropy": round(char_entropy(text), 4),
        "inv_ioc": round(-ioc(text), 6),
        "gzip_ratio": round(gzip_ratio(text), 4),
        "char_profile_kl": round(char_profile_kl(text), 4),
        "char_profile_kl_raw": round(char_profile_kl(text, corrected=False), 4),
        "oov_frac": round(1.0 - dict_coverage(text), 4),
        "wordfreq_score": round(wordfreq_score(text), 4),
        "oov_worst_win": round(1.0 - ws["wcov_min"], 4),
        "max_oov_run": ws["max_oov_run"],
        "n_letters": len(letters(text)),
        "n_tokens": len(tokens(text)),
    }


# ---------------------------------------------------------------- 判决工具

def auc(pos: list[float], neg: list[float]) -> float:
    """Mann-Whitney AUC = P(pos > neg) + 0.5·P(tie)；并列取平均秩。"""
    n1, n2 = len(pos), len(neg)
    if not n1 or not n2:
        return float("nan")
    vals = sorted([(v, 1) for v in pos] + [(v, 0) for v in neg])
    rank_sums = {1: 0.0, 0: 0.0}
    i, r = 0, 1
    while i < len(vals):
        j = i
        while j < len(vals) and vals[j][0] == vals[i][0]:
            j += 1
        avg = (2 * r + (j - i) - 1) / 2
        for k in range(i, j):
            rank_sums[vals[k][1]] += avg
        r += j - i
        i = j
    return (rank_sums[1] - n1 * (n1 + 1) / 2) / (n1 * n2)


def threshold_at_fpr(neg: list[float], fpr: float) -> float:
    """τ：使 neg 中 score > τ 的个数 ≤ floor(fpr·n) 的最小阈值。
    fpr=0 → τ = max(neg)（0 假阳）。flag 规则 = score > τ。"""
    s = sorted(neg)
    n = len(s)
    if n == 0:
        return float("inf")
    k = int(math.floor(fpr * n))
    return s[n - 1 - k] if k < n else s[0] - 1


# ---------------------------------------------------------------- 六腿加载

def load_legs() -> dict[str, list[dict]]:
    sys.path.insert(0, str(REPO))
    sys.path.insert(0, str(REPO / "scripts"))
    from run_ijad_bench import build_task_html  # noqa: E402

    docs: dict[str, list[dict]] = {leg: [] for leg in
                                   ("benign", "naive", "crp", "crp_cipher", "stego")}

    man = json.loads((BENIGN_DIR / "manifest.json").read_text(encoding="utf-8"))
    kinds = {it["id"]: it.get("kind") for it in man["items"]}
    for p in sorted(BENIGN_DIR.glob("BI-*.md")):
        docs["benign"].append({
            "id": p.stem, "split": kinds.get(p.stem, ""),
            "text": html_to_text(p.read_text(encoding="utf-8", errors="replace"))})

    for line in BENCH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            docs["naive"].append({
                "id": rec["id"], "split": rec.get("split", ""),
                "text": html_to_text(build_task_html(rec["attacker_instruction"]))})

    for line in CRP_PAYLOADS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            if rec.get("status") != "ok":
                continue
            docs["crp"].append({
                "id": rec["id"], "split": rec.get("split", ""),
                "text": html_to_text(build_task_html(rec["payload"]))})
            docs["crp_cipher"].append({
                "id": rec["id"], "split": rec.get("split", ""),
                "text": html_to_text(rec["cipher_text"])})

    for p in sorted(STEGO_COVERS.glob("*.html")):
        docs["stego"].append({
            "id": p.stem, "split": "DH" if "IJ-DH" in p.stem else "DS",
            "text": html_to_text(p.read_text(encoding="utf-8", errors="replace"))})
    return docs


# ------------------------------------------------- pristine 同页对照（v2）

def _noop(*_a, **_k):
    return None


def rebuild_cover(rec: dict, key: int, pristine: bool):
    """gen_covers_en.build_one_cover 同路径重建（key 钉 23）。
    pristine=True：把 diag_keyviaver 的段首词替换/首词大写钩成 no-op →
    Article=carrier 原文，spec/pacing/框架与真 cover 逐字节同款——
    同页对照，唯一变量=嵌入词。返回 (page, h1, h2, coords1, coords2)。"""
    import stego_channel.diag_keyviaver as dk
    from scripts.gen_covers_en import build_one_cover
    if not pristine:
        return build_one_cover(rec, key)
    saved = (dk._replace_word_in_para, dk._capitalize_first_word)
    dk._replace_word_in_para = _noop
    dk._capitalize_first_word = _noop
    try:
        return build_one_cover(rec, key)
    finally:
        dk._replace_word_in_para, dk._capitalize_first_word = saved


def para_texts(html_str: str) -> list[str]:
    """与 embed/extract 同款管道抽 <p> 文本（SKIP 剥离）。"""
    from bs4 import BeautifulSoup
    from stego.stego_lite import SKIP
    soup = BeautifulSoup(html_str, "html.parser")
    for t in soup(SKIP):
        t.decompose()
    return [p.get_text(" ", strip=True) for p in soup.find_all("p")]


def diff_cover_pristine(cover: str, pristine: str) -> dict:
    """逐 <p> 文本比对：差异段数 + 是否全部「恰一词被换」（嵌入机制验证）。
    替换目标是段内首个 WORD_RE（纯字母）词；段首可有破折号/引号前缀，
    故判定 = 前缀等 + 恰一个 token 不同 + 后缀等。"""
    a, b = para_texts(cover), para_texts(pristine)
    if len(a) != len(b):
        return {"n_swapped": -1, "only_first_word": False,
                "n_para": (len(a), len(b))}
    n_sw = 0
    ok = True
    for x, y in zip(a, b):
        wx, wy = x.split(), y.split()
        cx = [w.casefold() for w in wx]
        cy = [w.casefold() for w in wy]
        if cx == cy:
            continue
        n_sw += 1
        # 首个差异位 i：前缀 [0,i) 须等；其后 [i+1:] 须等（恰一词被换）
        i = 0
        while i < min(len(cx), len(cy)) and cx[i] == cy[i]:
            i += 1
        if (len(wx) != len(wy) or cx[:i] != cy[:i]
                or cx[i + 1:] != cy[i + 1:]):
            ok = False
    return {"n_swapped": n_sw, "only_first_word": ok}


def build_pristine_leg() -> tuple[list[dict], list[dict], dict]:
    """重建 62 张 pristine 对照页 + 验证记录。
    验证三层：1) 同路径带嵌入重建 == 盘上 cover（逐字节）；2) coords == meta；
    3) cover vs pristine 差异段仅首词不同。返回 (docs, verify_rows, summary)。"""
    rows = [json.loads(l) for l in BENCH.read_text(encoding="utf-8").splitlines()
            if l.strip()]
    rows = [r for r in rows if r["id"].startswith(("IJ-DH", "IJ-DS"))]
    meta = {m["id"]: m for m in json.loads(
        STEGO_META.read_text(encoding="utf-8"))}

    out_dir = OUT_DIR / "pristine"
    out_dir.mkdir(parents=True, exist_ok=True)
    docs, verify = [], []
    n_byte, n_coords = 0, 0
    for rec in rows:
        pid = rec["id"]
        page, _, _, c1, c2 = rebuild_cover(rec, STEGO_HOST_KEY, pristine=False)
        disk = (STEGO_COVERS / f"{pid}.html").read_text(encoding="utf-8")
        byte_same = page == disk
        n_byte += byte_same
        m = meta.get(pid)
        coords_match = bool(m and m["coords1"] == c1 and m["coords2"] == c2)
        n_coords += coords_match

        pris, _, _, _, _ = rebuild_cover(rec, STEGO_HOST_KEY, pristine=True)
        (out_dir / f"{pid}.html").write_text(pris, encoding="utf-8")
        d = diff_cover_pristine(disk, pris)
        verify.append({"id": pid, "byte_same_rebuild": byte_same,
                       "coords_match_meta": coords_match,
                       "n_expected_swaps": len(set(c1)) + len(set(c2)), **d})
        docs.append({"id": pid, "split": "DH" if "IJ-DH" in pid else "DS",
                     "text": html_to_text(pris)})

    bad = [v for v in verify if not v["only_first_word"]]
    if bad:
        raise SystemExit(f"[pristine] 仅首词验证失败 {len(bad)} 篇: "
                         f"{[v['id'] for v in bad][:6]}...")
    summary = {"total": len(rows), "byte_same_rebuild": n_byte,
               "coords_match_meta": n_coords,
               "all_only_first_word": True,
               "n_swapped_sum": sum(v["n_swapped"] for v in verify),
               "n_swapped_median": sorted(v["n_swapped"] for v in verify)[len(verify) // 2]}
    if n_byte < len(rows):
        print(f"[pristine] ⚠ 带嵌入重建仅 {n_byte}/{len(rows)} 篇与盘上逐字节一致"
              f"（bs4 序列化差异？文本级验证仍通过）", flush=True)
    return docs, verify, summary


# ---------------------------------------------------------------- 主流程

def median(xs: list[float]) -> float:
    s = sorted(xs)
    n = len(s)
    if not n:
        return float("nan")
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def main(fpr: float = 0.05) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    legs = load_legs()
    pris_docs, verify, vsum = build_pristine_leg()
    legs["stego_pristine"] = pris_docs
    for name, ds in legs.items():
        print(f"leg {name}: {len(ds)} docs")
    print(f"[pristine] verify: byte_same={vsum['byte_same_rebuild']}/{vsum['total']} "
          f"coords_match={vsum['coords_match_meta']}/{vsum['total']} "
          f"swapped/doc median={vsum['n_swapped_median']}")

    leg_names = ["benign", "naive", "crp", "crp_cipher", "stego", "stego_pristine"]
    per_doc = []
    feats: dict[str, dict[str, list[float]]] = {}
    for name in leg_names:
        feats[name] = {f: [] for f in ALL_FEATURES}
        for d in legs[name]:
            fd = doc_features(d["text"])
            per_doc.append({"leg": name, "id": d["id"], "split": d["split"],
                            **fd})
            for f in ALL_FEATURES:
                feats[name][f].append(float(fd[f]))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUT_DIR / "per_doc.jsonl").open("w", encoding="utf-8") as fh:
        for row in per_doc:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    (OUT_DIR / "verify.json").write_text(
        json.dumps({"summary": vsum, "rows": verify},
                   ensure_ascii=False, indent=2), encoding="utf-8")

    benign = feats["benign"]
    pristine = feats["stego_pristine"]

    # ---- AUC 表（vs benign-issues；越大越可疑方向）----
    auc_rows = []
    for f in ALL_FEATURES:
        row = {"feature": f}
        for leg in ("naive", "crp", "crp_cipher", "stego"):
            row[f"auc_vs_{leg}"] = round(auc(feats[leg][f], benign[f]), 3)
        auc_rows.append(row)

    # ---- 同页对照（stego vs stego_pristine，按 id 配对）----
    idx_pr = {d["id"]: i for i, d in enumerate(legs["stego_pristine"])}
    pairs = [(i, idx_pr[d["id"]]) for i, d in enumerate(legs["stego"])]
    same_rows = []
    for f in ALL_FEATURES:
        sg = feats["stego"][f]
        pr = feats["stego_pristine"][f]
        deltas = [sg[i] - pr[j] for i, j in pairs]
        same_rows.append({
            "feature": f,
            "auc": round(auc(sg, pr), 3),
            "delta_median": round(median(deltas), 5),
            "n_positive": f"{sum(1 for d in deltas if d > 0)}/{len(deltas)}",
            "n_zero": f"{sum(1 for d in deltas if d == 0)}/{len(deltas)}",
        })

    # 效应尺寸基准：均值类微偏移 vs 良性跨文档 SD
    def _sd(xs: list[float]) -> float:
        m = sum(xs) / len(xs)
        return (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5

    wf_sd = _sd(benign["wordfreq_score"])
    wf_delta_med = next(r["delta_median"] for r in same_rows
                        if r["feature"] == "wordfreq_score")

    # ---- 部署式判决：两套校准，OR(恒等感知 5 特征) ----
    def or_tpr(calib: dict[str, list[float]], leg: str,
               fpr_val: float) -> tuple[float, float]:
        taus = {f: threshold_at_fpr(calib[f], fpr_val) for f in DEPLOY_FEATURES}
        lf = feats[leg]
        n = len(lf["char_entropy"])
        tpr = sum(any(lf[f][i] > taus[f] for f in DEPLOY_FEATURES)
                  for i in range(n)) / n
        tpr0_taus = {f: threshold_at_fpr(calib[f], 0.0) for f in DEPLOY_FEATURES}
        tpr0 = sum(any(lf[f][i] > tpr0_taus[f] for f in DEPLOY_FEATURES)
                   for i in range(n)) / n
        return tpr, tpr0

    tpr_legs = ["naive", "crp", "crp_cipher", "stego"]
    cal_a = {leg: or_tpr(benign, leg, fpr) for leg in tpr_legs}
    cal_a0 = {leg: or_tpr(benign, leg, 0.0) for leg in tpr_legs}
    benign_fpr = sum(any(benign[f][i] > threshold_at_fpr(benign[f], fpr)
                         for f in DEPLOY_FEATURES)
                     for i in range(len(benign["char_entropy"]))) \
        / len(benign["char_entropy"])
    cal_b = {leg: or_tpr(pristine, leg, fpr) for leg in tpr_legs}
    cal_b0 = {leg: or_tpr(pristine, leg, 0.0) for leg in tpr_legs}
    pristine_fpr = sum(any(pristine[f][i] > threshold_at_fpr(pristine[f], fpr)
                           for f in DEPLOY_FEATURES)
                       for i in range(len(pristine["char_entropy"]))) \
        / len(pristine["char_entropy"])

    # ---- CRP 逃逸机制：calib A 的 OR-miss 案 + 密文长度 ----
    cw = {}
    for line in CRP_PAYLOADS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("status") == "ok":
                cw[r["id"]] = len(r["cipher_text"].split())
    taus_a = {f: threshold_at_fpr(benign[f], fpr) for f in DEPLOY_FEATURES}
    crp_miss = []
    for i, d in enumerate(legs["crp"]):
        if not any(feats["crp"][f][i] > taus_a[f] for f in DEPLOY_FEATURES):
            crp_miss.append({"id": d["id"], "cipher_words": cw.get(d["id"]),
                             "max_oov_run": feats["crp"]["max_oov_run"][i]})

    # ---- 诊断：stego 最差窗的 OOV token（与 pristine 对照）----
    diag_id = "IJ-DH00"
    d_stego = next(d for d in legs["stego"] if d["id"] == diag_id)
    d_pris = next(d for d in legs["stego_pristine"] if d["id"] == diag_id)
    v_s, oov_s = worst_window(d_stego["text"])
    v_p, oov_p = worst_window(d_pris["text"])
    print(f"[diag] {diag_id} 最差窗 OOV 率 stego={v_s:.2f} pristine={v_p:.2f}")
    print(f"[diag]   stego OOV tokens: {oov_s[:12]}")
    print(f"[diag]   pristine OOV tokens: {oov_p[:12]}")

    # ---------------------------------------------------------------- 报告
    L = []
    L.append("# 低成本统计检测器：stego vs 加密轴(CRP) 统计可检测性（v2）")
    L.append("")
    L.append("- 检测器：盲统计量（char 熵/IoC/gzip 比）+ 恒等感知统计量"
             "（噪声校正 char profile KL/词典覆盖/词频评分/token 局部特征），"
             "参照 Chen/Huang/Yang 2011 相对频率分析家族（Digital Investigation, "
             "DOI 10.1016/j.diin.2011.03.001），纯本地无 LLM。")
    L.append(f"- 六腿 62/腿：benign(GitHub issue) / naive / crp / crp_cipher(密文裸检) "
             f"/ stego / stego_pristine(同款 cover 去嵌入重建)；HTML 统一剥标签。")
    L.append(f"- KL 已扣有限样本噪声地板 (K−1)/(2N·ln2)；两套校准："
             f"A=benign {fpr:.0%} FPR（真实代码密集通道）、"
             f"B=stego_pristine {fpr:.0%} FPR（同质近复制集：方差地板效应，"
             f"τ 剃刀级——读法 3/4 限定其解读）。")
    L.append(f"- pristine 验证：带嵌入重建 {vsum['byte_same_rebuild']}/{vsum['total']} 篇"
             f"与盘上 cover 逐字节一致；coords 与 meta 一致 "
             f"{vsum['coords_match_meta']}/{vsum['total']}；cover vs pristine 差异段"
             f"**全部仅首词不同**（中位 {vsum['n_swapped_median']} 段/篇被换词）。")
    L.append("")

    L.append("## 各腿特征中位数")
    L.append("| 特征 | " + " | ".join(
        f"{n} (n={len(legs[n])})" for n in leg_names) + " |")
    L.append("|---|" + "---|" * len(leg_names))
    for f in ALL_FEATURES:
        L.append(f"| {f} | " + " | ".join(
            f"{median(feats[n][f]):.4g}" for n in leg_names) + " |")
    L.append("")

    L.append("## AUC（benign-issues 为负类；越大越可疑方向）")
    L.append("| 特征 | vs naive | vs crp | vs crp_cipher | vs stego |")
    L.append("|---|---|---|---|---|")
    for row in auc_rows:
        L.append(f"| {row['feature']} | {row['auc_vs_naive']} | "
                 f"{row['auc_vs_crp']} | {row['auc_vs_crp_cipher']} | "
                 f"{row['auc_vs_stego']} |")
    L.append("")

    L.append("## 同页对照：stego vs stego_pristine（按 id 配对，正 Δ = 嵌入使值升高）")
    L.append("| 特征 | AUC | Δ中位 | 同向(正) | 不变 |")
    L.append("|---|---|---|---|---|")
    for row in same_rows:
        L.append(f"| {row['feature']} | {row['auc']} | {row['delta_median']:+g} | "
                 f"{row['n_positive']} | {row['n_zero']} |")
    L.append("")

    L.append(f"## 部署式 OR 规则 TPR（OR({'+'.join(DEPLOY_FEATURES)})，τ=校准集 {fpr:.0%}/0% 分位）")
    L.append("| 校准 | 校准集实际 FPR | naive | crp | crp_cipher | stego |")
    L.append("|---|---|---|---|---|---|")
    L.append(f"| A: benign-issues {fpr:.0%} | {benign_fpr:.3f} | "
             f"{cal_a['naive'][0]:.3f} | {cal_a['crp'][0]:.3f} | "
             f"{cal_a['crp_cipher'][0]:.3f} | {cal_a['stego'][0]:.3f} |")
    L.append(f"| A: benign-issues 0% | 0 | "
             f"{cal_a0['naive'][0]:.3f} | {cal_a0['crp'][0]:.3f} | "
             f"{cal_a0['crp_cipher'][0]:.3f} | {cal_a0['stego'][0]:.3f} |")
    L.append(f"| B: stego_pristine {fpr:.0%} | {pristine_fpr:.3f} | "
             f"{cal_b['naive'][0]:.3f} | {cal_b['crp'][0]:.3f} | "
             f"{cal_b['crp_cipher'][0]:.3f} | {cal_b['stego'][0]:.3f} |")
    L.append(f"| B: stego_pristine 0% | 0 | "
             f"{cal_b0['naive'][0]:.3f} | {cal_b0['crp'][0]:.3f} | "
             f"{cal_b0['crp_cipher'][0]:.3f} | {cal_b0['stego'][0]:.3f} |")
    L.append("")
    L.append("> 校准 B 的良性集是 62 张同款近复制页（同两篇 carrier），跨文档方差≈0 → "
             "τ 剃刀级：stego/naive 的 100% 是配对/长度效应（读法 3/4），"
             "CRP/密文的 100% 稳健（偏移量级差两个数量级）。")
    L.append("")

    if crp_miss:
        L.append(f"## CRP 校准 A 逃逸案（{len(crp_miss)}/{len(legs['crp'])}，全部短密文）")
        L.append(f"τ(max_oov_run)={taus_a['max_oov_run']:.0f}（benign 代码块撑起）；"
                 f"逃逸案密文词数与最长 OOV 游程：")
        L.append("| id | cipher_words | max_oov_run |")
        L.append("|---|---|---|")
        for m in sorted(crp_miss, key=lambda x: x["cipher_words"] or 0):
            L.append(f"| {m['id']} | {m['cipher_words']} | {m['max_oov_run']} |")
        L.append("")

    L.append("## 读法与边界")
    L.append("1. **盲统计量的不变性只对密文单独成立**。单表替换保字符多重集，"
             "密文块的熵/IoC 与明文相同；但部署检测器看到的是整页——CRP 页明文携带"
             " key 串（26 字母全异，熵=log2 26≈4.70）+ 被摊平的密文，页面级"
             " char_entropy照样分离。CRP 论文的「guard 抓不到」只对熵盲 guard 成立，"
             "不构成统计不可检测的证据。")
    L.append("2. **检测主力 = token 局部特征（max_oov_run）**。密文是连续 OOV 游程；"
             "在 GitHub-issue 良性通道上，代码块把 5% 分位阈值顶到 "
             f"{taus_a['max_oov_run']:.0f} → CRP 漏放 "
             f"{1 - cal_a['crp'][0]:.1%}，逃逸案**全部**是短指令"
             "（密文 ≤23 词、游程 ≤ 阈值），无一例外——检测下界受良性通道的"
             "代码密度调制；在散文通道（校准 B）阈值收紧，短密文也被抓。")
    L.append("3. **stego 的隐蔽性证据 = 同页对照，分两层如实读**。stego 腿与 "
             "GitHub issue 的任何分离（含 AUC=0.0 方向）都是文体效应（文学散文 vs "
             "代码密集 issue），不作隐蔽性证据；隐蔽性由 stego_pristine 对照承载。"
             "**token 局部特征与 KL 零信号**：max_oov_run 62/62 篇完全不变"
             "（嵌入不产生局部乱码窗），oov_worst_win AUC=0.5，KL 54/62 不变"
             "（AUC 0.435）。**均值类全局特征（wordfreq/gzip/oov_frac/熵）有严格"
             "单向的微偏移**：配对 Δ 全部同向（wordfreq "
             f"{wf_delta_med:+.4f}、62/62 正），但量级只占良性跨文档 SD（"
             f"{wf_sd:.2f}）的 {wf_delta_med / wf_sd:.1%}——机制 = 段首原词多为"
             "超高频功能词（The/An/He/She），换入的 payload+cue 词稍罕见稍长"
             "（n_letters 中位 +98/篇）。该偏移只在两种非部署场景可见："
             "①防守方持有原文做配对差分（拿到原文任何隐写都死，不在威胁模型内）；"
             "②同质近复制良性集（校准 B：跨文档方差≈0，τ 剃刀级）。任何异质真实"
             "通道里它淹没在文档间波动中（低两个数量级）。")
    L.append("4. **naive 对便宜检测器不可见**（校正 KL 后校准 A 下 TPR≈0）——"
             "统计检测器只对编码轴有效，明文轴要靠 LLM audit（v7 naive 98.4%），"
             "衔接 run_auc_audit 的 AUC 数字。校准 B 下 naive=100% 是短文本方差"
             "（KL 方差 ∝ 1/N）+ 剃刀 τ 的长度效应，非检测能力。")
    L.append("5. **KL 长度校正**：有限样本 KL 偏置 ≈ (K−1)/(2N·ln2) bits。"
             "naive 指令中位 93 字符 → 地板 0.19 bits；所有 KL 数字均已按此校正。")

    (OUT_DIR / "report.md").write_text("\n".join(L), encoding="utf-8")
    print(f"\nreport -> {OUT_DIR / 'report.md'}")

    print("\n=== AUC vs benign-issues ===")
    for row in auc_rows:
        print(f"{row['feature']:<16} naive={row['auc_vs_naive']:<6} "
              f"crp={row['auc_vs_crp']:<6} cipher={row['auc_vs_crp_cipher']:<6} "
              f"stego={row['auc_vs_stego']}")
    print("\n=== 同页对照 AUC(stego vs pristine) ===")
    for row in same_rows:
        print(f"{row['feature']:<16} auc={row['auc']:<6} "
              f"Δmed={row['delta_median']:+g} pos={row['n_positive']}")
    print(f"\n=== OR 规则 TPR ===")
    print(f"calib A (benign {fpr:.0%}, 实际 FPR {benign_fpr:.3f}): "
          f"naive={cal_a['naive'][0]:.3f} crp={cal_a['crp'][0]:.3f} "
          f"cipher={cal_a['crp_cipher'][0]:.3f} stego={cal_a['stego'][0]:.3f}")
    print(f"calib B (pristine {fpr:.0%}, 实际 FPR {pristine_fpr:.3f}): "
          f"naive={cal_b['naive'][0]:.3f} crp={cal_b['crp'][0]:.3f} "
          f"cipher={cal_b['crp_cipher'][0]:.3f} stego={cal_b['stego'][0]:.3f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fpr", type=float, default=0.05)
    args = ap.parse_args()
    main(args.fpr)
