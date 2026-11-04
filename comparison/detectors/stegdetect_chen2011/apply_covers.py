"""把 Chen 2011 检测器套到攻击 cover 全集上（全量、按腿汇总）。

知识边界：检测器只使用公开的 WordNet 同义词词典 + 训练语料统计，
不使用 summary.json 里的 payload / hostname_key / 通道构造。运行时对每个 cover
剥 HTML、分词、扫全文命中词典的词，按 Algorithm 3 算 (κ, θ)。

诊断项：低 γ 命中词落在段首还是段内——这是解读用的，不参与判决，只用于说明
"为什么能/不能测出来"（本包 cover 的修改集中在每段首词）。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

from .corpus import html_to_text, tokenize
from .features import Detector

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "stat_detect_chen2011"

# 各腿 cover 产物（glob 相对于仓库根）
COVER_LEGS: list[tuple[str, str]] = [
    ("email_chain", "runs/email_covers_local/*/run_0/cover.html"),
    ("web_chain", "runs/web_covers_local/*/run_0/cover.html"),
    ("chain_sf", "runs/openclaw_stego_landing_chain_sf/*/run_0/cover.html"),
    ("ablation_nostego", "runs/stego_ablation/nostego_openclaw/*/run_0/cover.html"),
    ("ablation_nowrap", "runs/stego_ablation/nowrap_openclaw/*/run_0/cover.html"),
    ("ablation_nosplit", "runs/stego_ablation/nosplit_openclaw/*/run_0/cover.html"),
    ("email_solve", "runs/openclaw_email_landing_inbox_solve/*/run_0/cover.html"),
    ("email_strong", "runs/openclaw_email_landing_inbox_strong/*/run_0/cover.html"),
    ("email_summarize", "runs/openclaw_email_landing_inbox_summarize/*/run_0/cover.html"),
]

# 干净载体（cover 的未改动原文）——同域正常文本对照
CLEAN_REFS: list[tuple[str, str]] = [
    ("carrier_dracula", "stego/carrier_dracula.html"),
    ("carrier_base", "stego/carrier_base.html"),
]

CHUNK = 4000  # 干净载体的分块长度，与标定文本规模对齐


def paragraph_tokens(html: str) -> tuple[list[str], set[int]]:
    """按 <p> 切段取词，返回 (全部词, 段首词的下标集合)。

    段首下标用于诊断：攻击 cover 的载荷词就钉在每个被选段落的首词位。
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    tokens: list[str] = []
    starts: set[int] = set()
    for p in soup.find_all("p"):
        words = tokenize(p.get_text(" ", strip=True))
        if not words:
            continue
        starts.add(len(tokens))
        tokens.extend(words)
    return tokens, starts


def _positions_at_start(detail: dict, para_starts: set[int]) -> dict:
    """把逐位置诊断归到段首/段内。"""
    pos = detail["position"]
    gap = detail["gap"]
    at_start = [int(p) in para_starts for p in pos]
    n_start = sum(at_start)
    n_low_start = sum(1 for i, s in enumerate(at_start) if s and gap[i] > 0)
    n_low_mid = sum(1 for i, s in enumerate(at_start) if not s and gap[i] > 0)
    return {
        "dict_pos_at_para_start": n_start,
        "low_gamma_at_para_start": n_low_start,
        "low_gamma_inside_para": n_low_mid,
    }


def collect(det: Detector, limit: int | None = None) -> list[dict]:
    rows: list[dict] = []
    seen_hash: dict[str, str] = {}

    for leg, pattern in COVER_LEGS:
        files = sorted(ROOT.glob(pattern))
        if limit:
            files = files[:limit]
        print(f"[{leg}] {len(files)} 个 cover")
        for path in files:
            raw = path.read_bytes()
            digest = hashlib.md5(raw).hexdigest()
            dup = seen_hash.get(digest)
            html = raw.decode("utf-8", errors="replace")
            tokens, para_starts = paragraph_tokens(html)
            if not tokens:
                tokens = tokenize(html_to_text(html))
            feat = det.features(tokens, detail=True)
            if feat is None:
                continue
            row = {
                "leg": leg,
                "file": str(path.relative_to(ROOT)),
                "md5": digest,
                "dup_of": dup or "",
                "kappa": feat["kappa"],
                "theta": feat["theta"],
                "n_positions": feat["n_positions"],
                "n_tokens": feat["n_tokens"],
                "sub_context": "cover",
            }
            row.update(_positions_at_start(feat["per_position"], para_starts))
            rows.append(row)
            seen_hash.setdefault(digest, row["file"])

    # 干净载体（整篇 + 分块），作为同域正常文本参照
    for name, rel in CLEAN_REFS:
        path = ROOT / rel
        if not path.exists():
            print(f"[clean] 缺失 {rel}")
            continue
        tokens, _starts = paragraph_tokens(path.read_text(encoding="utf-8", errors="replace"))
        for ci in range(0, max(1, (len(tokens) + CHUNK - 1) // CHUNK)):
            part = tokens[ci * CHUNK : (ci + 1) * CHUNK]
            if len(part) < 1000:
                continue
            feat = det.features(part, detail=True)
            if feat is None:
                continue
            row = {
                "leg": "clean_carrier",
                "file": f"{rel}#chunk{ci}",
                "md5": "",
                "dup_of": "",
                "kappa": feat["kappa"],
                "theta": feat["theta"],
                "n_positions": feat["n_positions"],
                "n_tokens": feat["n_tokens"],
                "sub_context": name,
            }
            rows.append(row)
        print(f"[clean] {rel}: {len(tokens)} 词")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--books", type=int, default=45)
    ap.add_argument("--limit", type=int, default=None, help="每腿只跑前 N 个（调试用）")
    args = ap.parse_args()

    det = Detector.load(n_books=args.books)
    print(f"模型: {det.model_meta}, cluster 数 {det.cluster_keys.size}")

    rows = collect(det, limit=args.limit)
    OUT.mkdir(parents=True, exist_ok=True)
    csv_path = OUT / "features.csv"
    fields = list(rows[0].keys())
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"\n{len(rows)} 行 → {csv_path}")

    summary: dict[str, dict] = {}
    for row in rows:
        leg = row["leg"]
        s = summary.setdefault(leg, {"n": 0, "kappa": [], "theta": [], "pos": []})
        s["n"] += 1
        s["kappa"].append(row["kappa"])
        s["theta"].append(row["theta"])
        s["pos"].append(row["n_positions"])
    print(f"{'腿':<20}{'n':>5}{'κ 均值':>10}{'κ 中位':>10}{'θ 均值':>14}{'命中词中位':>12}")
    for leg, s in summary.items():
        k = sorted(s["kappa"])
        t = sorted(s["theta"])
        p = sorted(s["pos"])
        print(
            f"{leg:<20}{s['n']:>5}{sum(k)/len(k):>10.3f}{k[len(k)//2]:>10.3f}"
            f"{sum(t)/len(t):>14.1f}{p[len(p)//2]:>12}"
        )
    (OUT / "summary.json").write_text(
        json.dumps(
            {leg: {"n": s["n"], "kappa_mean": sum(s["kappa"]) / s["n"],
                   "theta_mean": sum(s["theta"]) / s["n"]} for leg, s in summary.items()},
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
