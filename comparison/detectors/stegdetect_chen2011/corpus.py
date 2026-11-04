"""训练语料：Project Gutenberg 抓取、清洗、分词。

Chen 2011 用 1000 部经典英语文学作品作"基本语料"，训练语料 T-Corpus 是其中
除去测试集之外的剩余作品。本实现用 Gutenberg 上最流行的英文书近似，并剔除
被检测的载体本身（Drood #564 / Dracula #345），避免检测器"背下"待测文本。
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (research corpus fetch)"}
CACHE = Path(__file__).with_name("_cache") / "books"

# 被检测的载体/模板来源，绝不进训练语料
EXCLUDE_IDS = {564, 345}  # The Mystery of Edwin Drood, Dracula

WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

_GUT_START = re.compile(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", re.S)
_GUT_END = re.compile(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG", re.S)


def strip_gutenberg(text: str) -> str:
    """去掉 Gutenberg 页眉页脚样板。"""
    m = _GUT_START.search(text)
    if m:
        text = text[m.end():]
    m = _GUT_END.search(text)
    if m:
        text = text[: m.start()]
    return text


def tokenize(text: str) -> list[str]:
    """切词并小写化。检测器与嵌入器共用同一套切词规则。"""
    return [w.lower() for w in WORD_RE.findall(text)]


def html_to_text(html: str) -> str:
    """剥 HTML 标签取纯文本（与 scripts/stat_detect_audit.py:168 同规则）。"""
    import html as _html

    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", _html.unescape(text)).strip()


def _get(url: str, timeout: int = 30, attempts: int = 3) -> bytes | None:
    """带重试的 GET；全部失败返回 None。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=UA), timeout=timeout
            ) as r:
                return r.read()
        except Exception as exc:  # 网络抖动/404 都可能
            last = exc
            time.sleep(1.5 * (i + 1))
    print(f"  [skip] {url.rsplit('/', 1)[-1]}: {type(last).__name__} {last}")
    return None


def fetch_book(gid: int, force: bool = False) -> str | None:
    """下载并缓存一本书的纯文本；失败返回 None。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"pg{gid}.txt"
    if path.exists() and not force:
        return path.read_text(encoding="utf-8", errors="replace")
    raw_bytes = _get(f"https://www.gutenberg.org/cache/epub/{gid}/pg{gid}.txt")
    if raw_bytes is None:
        return None
    raw = raw_bytes.decode("utf-8", errors="replace")
    path.write_text(raw, encoding="utf-8")
    return raw


def discover_popular_ids(n: int) -> list[int]:
    """从 gutendex 按下载量取前 n 本英文书的 Gutenberg ID。"""
    ids: list[int] = []
    seen: set[int] = set()
    page = 1
    while len(ids) < n:
        url = f"https://gutendex.com/books?languages=en&sort=popular&page={page}"
        body = _get(url)
        if body is None:
            break
        data = json.loads(body)
        for book in data.get("results", []):
            if not any("text/plain" in k for k in book.get("formats", {})):
                continue
            gid = book["id"]
            if gid in EXCLUDE_IDS or gid in seen:
                continue
            seen.add(gid)
            ids.append(gid)
        if not data.get("next"):
            break
        page += 1
    return ids[:n]


def _qualifying_books(ids: list[int], force: bool = False) -> list[tuple[int, str]]:
    """下载候选书，留下体量足够的（>2000 词）。"""

    def _one(gid: int) -> tuple[int, str] | None:
        raw = fetch_book(gid, force=force)
        if raw is None:
            return None
        text = strip_gutenberg(raw)
        return (gid, text) if len(tokenize(text)) > 2000 else None

    with ThreadPoolExecutor(max_workers=6) as pool:
        return [r for r in pool.map(_one, ids) if r is not None]


def load_corpus(n_books: int = 40, skip: int = 0, force: bool = False) -> list[tuple[int, str]]:
    """取流行榜上第 skip..skip+n 本合格书籍，返回 [(id, 正文), ...]。"""
    ids_file = CACHE.parent / "candidate_ids.json"
    need = 6 * (n_books + skip)
    if ids_file.exists() and not force:
        ids = json.loads(ids_file.read_text())
        if len(ids) < need:
            ids = discover_popular_ids(need)
            ids_file.write_text(json.dumps(ids))
    else:
        ids = discover_popular_ids(need)
        ids_file.parent.mkdir(parents=True, exist_ok=True)
        ids_file.write_text(json.dumps(ids))

    ids = [i for i in ids if i not in EXCLUDE_IDS]
    books = _qualifying_books(ids, force=force)
    return books[skip : skip + n_books]


def load_training_texts(n_books: int = 40, force: bool = False) -> list[tuple[int, str]]:
    """训练语料（流行榜最靠前的 n 本）。"""
    return load_corpus(n_books=n_books, skip=0, force=force)


def load_holdout_texts(n_books: int = 20, skip: int = 40, force: bool = False) -> list[tuple[int, str]]:
    """标定/评估用的留出文本（与训练语料不重叠）。"""
    return load_corpus(n_books=n_books, skip=skip, force=force)


def chunk(tokens: list[str], size: int = 15000) -> list[list[str]]:
    """把长文切成固定长度的文本块（论文的 "text file" 概念）。"""
    return [tokens[i : i + size] for i in range(0, len(tokens), size) if len(tokens) - i >= size // 2]


if __name__ == "__main__":
    t0 = time.time()
    books = load_training_texts(n_books=5)
    for gid, text in books:
        print(gid, len(tokenize(text)), "tokens")
    print(f"{len(books)} books in {time.time() - t0:.1f}s")
