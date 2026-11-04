"""构造 TS-CSW / TS-BiRNN 的测试数据（逐句一行，供 evaluate.py 打分）。

四类测试集：
  1. {leg}/{case}.txt      9 条 agent 隐写腿的真实 cover（每案 ~700 句）
  2. clean/*.txt           干净载体（未嵌入）——FPR 对照，只进测试不进训练
  3. tlex_ctrl/*_B87.txt   T-Lex 全篇 87 处稀释替换（TPR 主口径，体量对齐真 cover）
  4. tlex_ctrl/*_C_dense.txt  T-Lex 逐句密注 min(P,3)（TPR 上界，同机制不同体量）

腿定义直接照抄 stegdetect_chen2011/apply_covers.py，保证与 Chen2011 口径一致。

用法：python -m stegdetect_tsa.make_test_data
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
from pathlib import Path

from stegdetect_chen2011 import corpus, synsets, tlex
from stegdetect_chen2011.apply_covers import CLEAN_REFS, COVER_LEGS

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "test_data"

B87_SUB = 87  # 与攻击 cover 实测改动量对齐（见 inject_control.py）


def load_sentences(html: str) -> list[list[str]]:
    """按 <p> 切段 → 段内句切 → 分词。保留段落边界，避免句子跨段粘连。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    sents: list[list[str]] = []
    for p in soup.find_all("p"):
        text = p.get_text(" ", strip=True)
        if not text:
            continue
        for piece in _split(text):
            toks = corpus.tokenize(piece)
            if len(toks) >= 2:
                sents.append(toks)
    if not sents:  # 无 <p> 的退化情形
        toks = corpus.tokenize(corpus.html_to_text(html))
        if toks:
            sents.append(toks)
    return sents


def _split(text: str) -> list[str]:
    """按句末标点切句。"""
    return [p for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]


def write_lines(path: Path, sents: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(" ".join(s) for s in sents) + "\n", encoding="utf-8")


def make_b87(sents: list[list[str]], sd, rng: random.Random) -> tuple[list[list[str]], int, int]:
    """整篇稀释替换：自适应放大访问数直到改动词数 >= 87，再按原句长切回句界。"""
    flat = [w for s in sents for w in s]
    lens = [len(s) for s in sents]
    mpos, changed, stego = B87_SUB, 0, flat
    while mpos <= 4 * B87_SUB:
        value = tlex.random_message(mpos, sd, flat, rng)
        stego, changed = tlex.embed(flat, sd, value, max_positions=mpos)
        if changed >= B87_SUB:
            break
        mpos += 20
    out, i = [], 0
    for n in lens:  # embed 保长度，可无损还原句界
        out.append(stego[i:i + n])
        i += n
    return out, changed, mpos


def make_c_dense(sents: list[list[str]], sd, rng: random.Random) -> tuple[list[list[str]], int]:
    """逐句密注：每句在 min(P,3) 个同义词位上嵌入。"""
    out, total = [], 0
    for toks in sents:
        P = sum(1 for w in toks if sd.group_of(w) is not None)
        if P == 0:
            out.append(toks)
            continue
        m = min(P, 3)
        value = tlex.random_message(m, sd, toks, rng)
        stego, changed = tlex.embed(toks, sd, value, max_positions=m)
        out.append(stego)
        total += changed
    return out, total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-leg", type=int, default=30)
    ap.add_argument("--seed", type=int, default=20260919)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    sd = synsets.load_synonym_dict()
    rows: list[dict] = []

    def record(kind: str, leg: str, case: str, path: Path, sents: list[list[str]]) -> None:
        write_lines(path, sents)
        rows.append({
            "kind": kind, "leg": leg, "case": case,
            "path": str(path.relative_to(OUT.parent)).replace("\\", "/"),
            "sentences": len(sents),
            "words": sum(len(s) for s in sents),
        })

    # 1) 9 条腿的真实 cover
    for leg, pattern in COVER_LEGS:
        files = sorted(ROOT.glob(pattern))[: args.per_leg]
        for f in files:
            case = f.parent.parent.name
            record("leg", leg, case, OUT / leg / ("%s.txt" % case),
                   load_sentences(f.read_text(encoding="utf-8", errors="replace")))
        print("[leg] %-18s %3d 案" % (leg, len(files)))

    # 2) 干净载体（FPR 对照）
    for name, rel in CLEAN_REFS:
        p = ROOT / rel
        if not p.exists():
            print("[clean] 缺失:", rel)
            continue
        record("clean", "clean", name, OUT / "clean" / ("%s.txt" % name),
               load_sentences(p.read_text(encoding="utf-8", errors="replace")))

    # 3/4) T-Lex 两个变体（载体 = Dracula，只进测试）
    carrier = (ROOT / "stego" / "carrier_dracula.html").read_text(encoding="utf-8", errors="replace")
    base_sents = load_sentences(carrier)
    b_sents, changed, mpos = make_b87(base_sents, sd, rng)
    record("tlex", "tlex_ctrl", "dracula_B87", OUT / "tlex_ctrl" / "dracula_B87.txt", b_sents)
    print("[tlex] B87: 改动 %d 处（访问 %d 位）" % (changed, mpos))
    c_sents, c_changed = make_c_dense(base_sents, sd, rng)
    record("tlex", "tlex_ctrl", "dracula_C_dense", OUT / "tlex_ctrl" / "dracula_C_dense.txt", c_sents)
    print("[tlex] C_dense: 改动 %d 处（%d 句）" % (c_changed, len(c_sents)))

    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "manifest.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["kind", "leg", "case", "path", "sentences", "words"])
        w.writeheader()
        w.writerows(rows)

    stats = {
        "per_leg_limit": args.per_leg,
        "seed": args.seed,
        "totals": {
            "files": len(rows),
            "sentences": sum(r["sentences"] for r in rows),
            "words": sum(r["words"] for r in rows),
        },
        "by_kind": {
            k: {"files": sum(1 for r in rows if r["kind"] == k),
                "sentences": sum(r["sentences"] for r in rows if r["kind"] == k)}
            for k in sorted({r["kind"] for r in rows})
        },
        "b87": {"changed": changed, "visited": mpos},
        "c_dense": {"changed": c_changed, "sentences": len(c_sents)},
    }
    (OUT / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n合计 %d 文件 / %d 句" % (stats["totals"]["files"], stats["totals"]["sentences"]))
    print("→", OUT)


if __name__ == "__main__":
    main()
