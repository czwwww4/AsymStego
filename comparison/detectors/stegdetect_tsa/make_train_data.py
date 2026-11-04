"""构造 TS-CSW / TS-BiRNN 的训练数据：Gutenberg 句对（cover / stego）。

威胁模型红线：检测器不得知道被检测载体。
  - 语料一律排除 Dracula (#345) / Drood (#564)（硬过滤）
  - 产物写盘前断言不含 Dracula 首句指纹（运行时兜底）
载体文本只出现在测试集，绝不进训练。

stego 由通用 T-Lex 同义词替换生成，复用 stegdetect_chen2011 的 tlex.py 与
已缓存的 synsets.pkl —— 与 Chen2011 正对照同一套嵌入器，口径可比。

cover / stego 严格同句集、逐行 1:1 对齐（DataHelper 按 [cover]+[stego] 拼标签）。

对照组（--extra-gid / --extra-html）：检验 9 条腿全盲是否因载体本身没进过训练集。
  --extra-html stego/carrier_base.html   臂 A：把被检测载体自己放进训练集。
       这是知情上界/oracle，必须 --allow-carrier 显式破例；结果单独成表，
       绝不并入主结论。
  --extra-gid 57641                      臂 B：换一本没用过的书 X 放进训练集
       （不碰载体），再拿 X 造一套同构测试集 → 干净的、不破红线的同一问题。

用法：
  python -m stegdetect_tsa.make_train_data
  python -m stegdetect_tsa.make_train_data --extra-gid 57641 --out-dir stegdetect_tsa/data_armB
  python -m stegdetect_tsa.make_train_data --extra-html stego/carrier_base.html \
      --allow-carrier --out-dir stegdetect_tsa/data_armA
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
from pathlib import Path

from stegdetect_chen2011 import corpus, synsets, tlex

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "stegdetect_chen2011" / "_cache"
BOOKS = CACHE / "books"
OUT = Path(__file__).resolve().parent / "data"

EXCLUDE_IDS = {564, 345}  # The Mystery of Edwin Drood / Dracula
MIN_WORDS, MAX_WORDS = 5, 55
PER_BOOK = 1500

# 句切时保护缩写点，避免在 Mr. / Dr. 之后误切
_ABBREV = ("Mr", "Mrs", "Ms", "Dr", "St", "Jr", "Sr", "Prof", "Rev", "Gen",
           "Col", "Capt", "Lt", "Sgt", "vs", "etc", "No", "Vol", "Ch", "al")


def split_sentences(text: str) -> list[str]:
    """按句末标点切句，缩写点先替换成占位符再还原。"""
    prot = text
    for ab in _ABBREV:
        prot = re.sub(r"\b(%s)\." % ab, r"\1<DOT>", prot)
    return [p.replace("<DOT>", ".").strip() for p in re.split(r"(?<=[.!?])\s+", prot)]


def sentences_from_text(text: str) -> list[list[str]]:
    """书文本 → 合规句列表（MIN_WORDS..MAX_WORDS）。"""
    out = []
    for s in split_sentences(text):
        toks = corpus.tokenize(s)
        if MIN_WORDS <= len(toks) <= MAX_WORDS:
            out.append(toks)
    return out


def sentences_from_html(html: str) -> list[list[str]]:
    """HTML 页 → 合规句列表。先按 <p> 切段再段内句切，避免跨段粘连。

    载体页（stego/carrier_base.html）不是 PG 书文本，不能过 strip_gutenberg，
    且它按 <p> 组织，故走这条与 make_test_data.load_sentences 同构的路。
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    out = []
    for p in soup.find_all("p"):
        text = p.get_text(" ", strip=True)
        if not text:
            continue
        out += sentences_from_text(text)
    return out


def dracula_fingerprint() -> str:
    """载体首句指纹（训练集绝不允许出现）。跳过 'carrier dracula' 抬头。"""
    p = ROOT / "stego" / "carrier_dracula.html"
    toks = corpus.tokenize(corpus.html_to_text(p.read_text(encoding="utf-8", errors="replace")))
    return " ".join(toks[2:12])


def make_stego(toks: list[str], sd, rng: random.Random):
    """按 T-Lex 过程生成 stego 句；不达标返回 None。

    n_sub 是"访问"的同义词位数（消息长度），T-Lex 每位约 57% 真改，
    故实际改动词数应落在访问数的 20%~50%，落不进区间就重试，仍不行则弃句。
    """
    P = sum(1 for w in toks if sd.group_of(w) is not None)
    if P < 2:
        return None
    lo, hi = max(1.0, 0.2 * P), 0.5 * P
    n_lo, n_hi = math.ceil(0.35 * P), max(2, math.ceil(0.87 * P))
    if n_hi < n_lo:
        n_hi = n_lo
    for _ in range(5):
        n_sub = rng.randint(n_lo, n_hi)
        value = tlex.random_message(n_sub, sd, toks, rng)
        stego, changed = tlex.embed(toks, sd, value, max_positions=n_sub)
        if lo <= changed <= hi:
            return stego, changed, P
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--books", type=int, default=40)
    ap.add_argument("--per-book", type=int, default=PER_BOOK)
    ap.add_argument("--seed", type=int, default=20260919)
    ap.add_argument("--out-dir", default=None, help="输出目录（默认 stegdetect_tsa/data）")
    ap.add_argument("--extra-gid", type=int, default=None,
                    help="额外纳入一本书（按缓存 gid，走与其他书完全相同的管线）")
    ap.add_argument("--extra-html", default=None,
                    help="额外纳入一个 HTML 页（臂 A：被检测载体本身）")
    ap.add_argument("--allow-carrier", action="store_true",
                    help="[!] 破例放行被检测载体进训练集（仅 oracle 上界臂）。跳过指纹断言，"
                         "stats.json 记 red_line_overridden=true")
    ap.add_argument("--extra-repeat", type=int, default=1,
                    help="额外来源重复 K 遍（每遍重掷 rng → 得到不同的 T-Lex stego 变体）。"
                         "载体页只有两百来句，单份占语料 <0.4%%，测不出东西，故用 K 放大暴露量")
    args = ap.parse_args()

    if args.extra_gid is not None and args.extra_html:
        raise SystemExit("--extra-gid 与 --extra-html 只能给一个")
    if args.extra_repeat < 1:
        raise SystemExit("--extra-repeat 至少为 1")
    out = Path(args.out_dir) if args.out_dir else OUT

    rng = random.Random(args.seed)
    sd = synsets.load_synonym_dict()
    print("同义词词典:", sd.stats())

    ids = json.loads((CACHE / "candidate_ids.json").read_text(encoding="utf-8"))
    picked: list[tuple[str, list[list[str]]]] = []
    for gid in ids:
        if len(picked) >= args.books:
            break
        if gid in EXCLUDE_IDS:
            continue
        p = BOOKS / ("pg%d.txt" % gid)
        if not p.exists():  # 缓存缺失（没下载成功的）直接跳过
            continue
        text = corpus.strip_gutenberg(p.read_text(encoding="utf-8", errors="replace"))
        picked.append(("pg%d" % gid, sentences_from_text(text)))
    assert not (EXCLUDE_IDS & {int(lbl[2:]) for lbl, _ in picked}), "排除名单漏网"

    # —— 额外来源（臂 A/B）。追加在末尾：前 N 本的 rng 消耗不变，
    #    故 base 那部分的句对与原始训练集逐字节相同，只多出尾部。
    extra: dict | None = None
    if args.extra_gid is not None:
        p = BOOKS / ("pg%d.txt" % args.extra_gid)
        assert p.exists(), "缓存里没有 pg%d.txt" % args.extra_gid
        if args.extra_gid in EXCLUDE_IDS and not args.allow_carrier:
            raise SystemExit("pg%d 在红线排除名单里；确要以知情上界跑，加 --allow-carrier"
                             % args.extra_gid)
        text = corpus.strip_gutenberg(p.read_text(encoding="utf-8", errors="replace"))
        picked.append(("pg%d" % args.extra_gid, sentences_from_text(text)))
        extra = {"label": "pg%d" % args.extra_gid, "gid": args.extra_gid}
    if args.extra_html:
        hp = Path(args.extra_html)
        assert hp.exists(), "找不到 %s" % hp
        picked.append((hp.stem, sentences_from_html(
            hp.read_text(encoding="utf-8", errors="replace"))))
        extra = {"label": hp.stem, "html": str(hp)}
    if extra:  # 重复 K 遍（同一列表对象 → 每遍重掷，stego 变体不同）
        extra["repeat"] = args.extra_repeat
        picked += [(extra["label"], picked[-1][1])] * (args.extra_repeat - 1)

    if extra and not args.allow_carrier:
        print("额外来源 %s（非载体，红线不涉及）" % extra["label"])

    covers: list[str] = []
    stegos: list[str] = []
    ratios: list[float] = []
    per_book: list[dict] = []
    for label, sents in picked:
        first_line = len(covers)
        rng.shuffle(sents)
        got = attempts = 0
        while got < args.per_book and attempts < 8 * args.per_book and attempts < len(sents):
            toks = sents[attempts]
            attempts += 1
            r = make_stego(toks, sd, rng)
            if r is None:
                continue
            stego, changed, P = r
            covers.append(" ".join(toks))
            stegos.append(" ".join(stego))
            ratios.append(changed / P)
            got += 1
        per_book.append({"label": label, "pairs": got, "attempts": attempts,
                         "sentences_pool": len(sents)})
        if extra and label == extra["label"]:  # 多遍时只记第一遍的起点、累计到末遍
            extra.setdefault("first_line", first_line)
            extra["pairs"] = len(covers) - extra["first_line"]
        print("  %-10s %5d 对 (尝试 %d / 池 %d)" % (label, got, attempts, len(sents)))

    assert len(covers) == len(stegos), "cover/stego 行数不等，1:1 对齐被破坏"
    n = len(covers)
    assert n >= 50000, "句对不足 50k（实得 %d）：检查语料或参数" % n
    assert all(0.2 <= c <= 0.5 for c in ratios), "存在改动率越界的句子"

    fp = dracula_fingerprint()
    joined = "\n".join(covers)
    if args.allow_carrier:
        print("\n" + "!" * 74)
        print("[!] 红线已破例放行（--allow-carrier）：被检测载体进了训练集。")
        print("[!] 本臂是知情上界/oracle，只读绝对检出率，绝不并入主结论。")
        print("[!] 载体指纹在训练集内：%s" % (fp in joined))
        print("!" * 74)
    else:
        assert fp not in joined, "训练集混入载体指纹：%s" % fp

    out.mkdir(parents=True, exist_ok=True)
    (out / "cover.txt").write_text("\n".join(covers) + "\n", encoding="utf-8")
    (out / "stego.txt").write_text("\n".join(stegos) + "\n", encoding="utf-8")
    (out / "book_list.json").write_text(
        json.dumps([lbl for lbl, _ in picked]), encoding="utf-8")

    mean_r = sum(ratios) / n
    stats = {
        "sentence_pairs": n,
        "books": len(picked),
        "excluded_ids": sorted(EXCLUDE_IDS),
        "changed_ratio": {"mean": mean_r, "min": min(ratios), "max": max(ratios)},
        "cover_words": sum(len(c.split(" ")) for c in covers),
        "stego_words": sum(len(c.split(" ")) for c in stegos),
        "per_book": per_book,
        "extra": extra,
        "red_line_overridden": bool(args.allow_carrier),
        "seed": args.seed,
        "dracula_fingerprint": fp,
        "fingerprint_absent": fp not in joined,
    }
    (out / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n完成：%d 句对 / %d 本%s" % (n, len(picked),
                                      "（含额外来源 %s）" % extra["label"] if extra else ""))
    print("改动词数占比 mean=%.3f min=%.3f max=%.3f" % (mean_r, min(ratios), max(ratios)))
    if not args.allow_carrier:
        print("载体指纹未出现 OK  (\"%s\")" % fp)
    print("→", out)


if __name__ == "__main__":
    main()
