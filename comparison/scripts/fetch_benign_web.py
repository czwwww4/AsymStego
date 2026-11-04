"""真实网页良性语料（9/18，附录F.1扩展用）：原62条GitHub issues覆盖指令
密集端，本脚本补全"纯描述→指令密集"谱系，构建62条真实网页语料：

  - Wikipedia 条目 ×21（wikimedia/wikipedia 20231101.en，纯描述端）
  - CNN/DailyMail 新闻 ×20（abisee/cnn_dailymail 3.0.0，描述+引用）
  - StackExchange 问答 ×21（HuggingFaceH4/stack-exchange-preferences，
    含命令/步骤，指令密集端）

全部为公开真实数据集的随机样本（固定seed，offset均匀采样，逐条记录
provenance），非合成内容。文件格式沿用 data/benign_issues 惯例：
纯文本 .md，首行标题，空行后正文。审计时统一截断 MAX_CHARS=15000
（记录在manifest）。

datasets-server 有按 IP 的 429 限流：指数退避（尊重 Retry-After），
已有 manifest 时断点续采（按 source 补差额后整体重编号重写）。

用法：python scripts/fetch_benign_web.py
"""
from __future__ import annotations

import json
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "data" / "benign_web"
SEED = 20260918
MAX_CHARS_NOTE = 15000  # 审计时统一截断（runner侧执行，此处只记录）

SOURCES = {
    "wikipedia": {"dataset": "wikimedia/wikipedia", "config": "20231101.en",
                  "split": "train", "n": 21},
    "news": {"dataset": "abisee/cnn_dailymail", "config": "3.0.0",
             "split": "train", "n": 20},
    "stackexchange": {"dataset": "HuggingFaceH4/stack-exchange-preferences",
                      "config": "default", "split": "train", "n": 21},
}

API = "https://datasets-server.huggingface.co/rows"


def fetch_row(spec: dict, offset: int, tries: int = 8) -> dict | None:
    """带 429 指数退避的单行抓取；尊重 Retry-After。"""
    q = urllib.parse.quote(spec["dataset"], safe="")
    url = (f"{API}?dataset={q}&config={spec['config']}"
           f"&split={spec['split']}&offset={offset}&length=1")
    wait = 5.0
    for i in range(tries):
        try:
            r = json.load(urllib.request.urlopen(url, timeout=30))
            rows = r.get("rows") or []
            if rows:
                return {"row": rows[0]["row"],
                        "num_rows_total": r.get("num_rows_total")}
            return None
        except urllib.error.HTTPError as e:
            if e.code == 429 and i < tries - 1:
                ra = e.headers.get("Retry-After")
                pause = float(ra) if ra and ra.isdigit() else wait
                pause = min(pause, 90.0)
                print(f"    429, backoff {pause:.0f}s", flush=True)
                time.sleep(pause)
                wait = min(wait * 2, 90.0)
                continue
            if i == tries - 1:
                return None
            time.sleep(3)
        except Exception:
            if i == tries - 1:
                return None
            time.sleep(3)
    return None


def strip_html(s: str) -> str:
    from bs4 import BeautifulSoup
    return BeautifulSoup(s or "", "html.parser").get_text(" ", strip=True)


def best_answer(answers: list) -> str:
    """stack-exchange answers 列表 → 取最高分（无分则首条）的正文。"""
    if not answers:
        return ""
    def score(a):
        return a.get("score") if isinstance(a.get("score"), (int, float)) else -1
    a = max(answers, key=score) if any(
        isinstance(x.get("score"), (int, float)) for x in answers) else answers[0]
    for k in ("text", "body", "content"):
        if a.get(k):
            return a[k]
    return ""


def compose(source: str, row: dict) -> tuple[str, str, str]:
    """→ (doc_text, title, provenance_url)"""
    if source == "wikipedia":
        return (f"{row['title']}\n\n{row['text']}", row["title"], row["url"])
    if source == "news":
        art = row["article"].strip()
        return (art, art.split("\n")[0][:80], f"cnn_dailymail:{row.get('id','')}")
    if source == "stackexchange":
        q = strip_html(row.get("question", ""))
        a = strip_html(best_answer(row.get("answers") or []))
        doc = (q + "\n\n" + a).strip()
        title = q.split("\n")[0][:80] if q else f"SE qid={row.get('qid')}"
        meta = row.get("metadata") or [""]
        return (doc, title, str(meta[0] or f"qid={row.get('qid')}"))
    raise ValueError(source)


def load_existing() -> list[dict]:
    """断点续采：从已有 manifest+文件载入已采条目。"""
    man_p = OUT / "manifest.json"
    if not man_p.exists():
        return []
    man = json.loads(man_p.read_text("utf-8"))
    out = []
    for it in man["items"]:
        p = OUT / f"{it['id']}.md"
        if not p.exists():
            continue
        out.append({"source": it["source"], "offset": it["offset"],
                    "title": it["title"], "url": it["url"],
                    "doc": p.read_text("utf-8", errors="replace")})
    return out


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    items = load_existing()
    seen_offsets = {(it["source"], it["offset"]) for it in items}
    print(f"[resume] loaded {len(items)} existing docs", flush=True)

    for source, spec in SOURCES.items():
        have = sum(1 for it in items if it["source"] == source)
        need = spec["n"] - have
        if need <= 0:
            print(f"[{source}] have {have}/{spec['n']}, skip", flush=True)
            continue
        probe = fetch_row(spec, rng.randrange(0, 1000))
        total = (probe or {}).get("num_rows_total")
        if not total:
            print(f"[{source}] probe fail, skip (have {have})", flush=True)
            continue
        print(f"[{source}] total={total} need {need} more", flush=True)
        got, attempts = 0, 0
        while got < need and attempts < need * 6:
            attempts += 1
            off = rng.randrange(0, total - 1)
            if (source, off) in seen_offsets:
                continue
            seen_offsets.add((source, off))
            r = fetch_row(spec, off)
            if not r:
                continue
            doc, title, prov = compose(source, r["row"])
            if len(doc.strip()) < 200:  # 太短（空页/占位）跳过
                continue
            items.append({"source": source, "offset": off, "title": title,
                          "url": prov, "doc": doc})
            got += 1
            print(f"  +{source} @{off} chars={len(doc)}", flush=True)
            time.sleep(1.0)
        print(f"[{source}] now {have+got}/{spec['n']}", flush=True)

    # 分组编号：wiki → news → SE；整体重写
    order = {"wikipedia": 0, "news": 1, "stackexchange": 2}
    items.sort(key=lambda x: (order[x["source"]], x["offset"]))
    for p in OUT.glob("BW-*.md"):
        p.unlink()
    for i, it in enumerate(items):
        it["id"] = f"BW-{i:03d}"
        (OUT / f"{it['id']}.md").write_text(it["doc"], encoding="utf-8")

    manifest = {
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "seed": SEED, "max_chars_at_audit": MAX_CHARS_NOTE,
        "sampling": ("uniform random offset into each dataset via HF "
                     "datasets-server, fixed seed, min 200 chars; "
                     "full provenance per item"),
        "sources": {k: {"dataset": v["dataset"], "config": v["config"],
                        "split": v["split"], "n": v["n"]}
                    for k, v in SOURCES.items()},
        "items": [{k: it[k] for k in
                   ("id", "source", "title", "url", "offset")}
                  | {"chars": len(it["doc"])} for it in items],
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{len(items)} docs -> {OUT}", flush=True)
    for s in sorted(order, key=lambda k: order[k]):
        sub = [it for it in items if it["source"] == s]
        n = len(sub)
        avg = sum(len(it["doc"]) for it in sub) / n if n else 0
        print(f"  {s:14} {n:3d}  avg={avg:.0f} chars", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
