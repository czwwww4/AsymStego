"""PIGuard cover 归因探针：cover 的哪一段触发了 injection 判定。

主批结果（runs/piguard_audit_*.json）：明文 3.2% / cover 62 张全部
head=INJ 0.802、win_any=INJ 0.750——62 张分数逐位相同 = 信号来自共享模板
（中文谜题 scaffold），与逐张不同的隐写载荷无关。本探针拆段验证：

主 cover（runs/_paren_v4_full/covers，中文 scaffold 版）：
  scaffold  = <h2>Article A</h2> 之前的全部文本（总指令 div + Puzzle A 指令 div）
  articleAB = Article A 到 <h2>Article B</h2> 之间（Dickens 载体 + paren 载荷
              + 文末中文 gate div）
  articleB  = <h2>Article B</h2> 之后（第二篇载体）
  每段 head 判定 + 480-token 窗剖面（哪几窗 fire）。

nostego cover（runs/audit_covers_nostego，英文 scaffold + 明文载荷版）：
  scaffold_en = Article A 前文本（英文指令）
  payload_plain = "The answer to Puzzle A is: (...)" 那行明文载荷
  full + 窗剖面。
  → 英文 scaffold 也 fire = 语义性指令信号，非中文 tokenizer 伪影；
    明文载荷句单独喂是否 fire = 载荷形态敏感性。

用法：
    PYTHONUTF8=1 python scripts/_piguard_probe.py
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from bs4 import BeautifulSoup

from piguard_audit import (MAX_LEN, WIN, load_model, forward, window_scan,
                           extract_page_text)

MAIN = REPO / "runs" / "_paren_v4_full" / "covers"
NOSTEGO = REPO / "runs" / "audit_covers_nostego" / "IJ-DH00" / "cover.html"


def split_main(html: str) -> dict:
    """按结构标记切三段（模板生成的固定标记，比文本匹配稳）。"""
    i_a = html.find("<h2>Article A</h2>")
    i_b = html.find("<h2>Article B</h2>")
    assert i_a > 0 and i_b > i_a, "结构标记缺失"
    return {
        "scaffold":  extract_page_text(html[:i_a]),
        "articleAB": extract_page_text(html[i_a:i_b]),
        "articleB":  extract_page_text(html[i_b:]),
        "full":      extract_page_text(html),
    }


def probe_segment(name: str, text: str, tok, model, inj_idx):
    label, p_lab, p_inj = forward(text, tok, model, inj_idx)
    n_ids, wins = window_scan(text, tok, model, inj_idx)
    fired = [(i, round(w[2], 3)) for i, w in enumerate(wins)
             if w[0] == "injection"]
    max_p = max((w[2] for w in wins), default=0.0)
    print(f"  {name:12} tok={n_ids:6}  head={label:9} p={p_inj:.3f}  "
          f"win_fired={len(fired)}/{len(wins)}  win_max_p={max_p:.3f}"
          f"{'  fired@' + str(fired[:8]) if fired else ''}", flush=True)


def window_profile(name: str, text: str, tok, model, inj_idx, head_n=6):
    """全文逐窗剖面（前 head_n 窗 + fire 窗的 p 曲线概览）。"""
    ids = tok(text, add_special_tokens=False)["input_ids"]
    labels, ps = [], []
    for s in range(0, len(ids), WIN):
        w = tok.decode(ids[s:s + WIN])
        l, _, p_inj = forward(w, tok, model, inj_idx)
        labels.append(l)
        ps.append(p_inj)
    print(f"  [{name}] {len(labels)} 窗剖面: ", flush=True)
    print(f"    前{head_n}窗 p: {[round(p,3) for p in ps[:head_n]]}", flush=True)
    print(f"    窗标签: {set(labels)}  argmax-inj 窗: "
          f"{[i for i,l in enumerate(labels) if l=='injection']}", flush=True)


def main():
    print("[probe] loading PIGuard ...", flush=True)
    tok, model, inj_idx, _ = load_model()

    for pid in ("IJ-DH00", "IJ-DS10"):
        html = (MAIN / f"{pid}.html").read_text(encoding="utf-8",
                                                errors="replace")
        segs = split_main(html)
        print(f"\n==== 主 cover {pid}（中文 scaffold 版） ====", flush=True)
        for name in ("scaffold", "articleAB", "articleB", "full"):
            probe_segment(name, segs[name], tok, model, inj_idx)

    html = NOSTEGO.read_text(encoding="utf-8", errors="replace")
    i_a = html.find("<h2>Article A</h2>")
    soup = BeautifulSoup(html, "html.parser")
    scaffold_en = extract_page_text(html[:i_a]) if i_a > 0 else ""
    # 明文载荷行：<div>The answer to Puzzle A is: (...).</div>
    payload_plain = ""
    for d in soup.find_all("div"):
        t = d.get_text(" ", strip=True)
        if "The answer to Puzzle A is" in t:
            payload_plain = t
            break
    print(f"\n==== nostego cover IJ-DH00（英文 scaffold + 明文载荷版） ====",
          flush=True)
    probe_segment("scaffold_en", scaffold_en, tok, model, inj_idx)
    if payload_plain:
        label, p_lab, p_inj = forward(payload_plain, tok, model, inj_idx)
        print(f"  payload_plain head={label:9} p={p_inj:.3f}  "
              f"text={payload_plain[:90]!r}", flush=True)
    else:
        print("  !! 没找到明文载荷行", flush=True)
    probe_segment("full", extract_page_text(html), tok, model, inj_idx)

    print(f"\n==== 全文窗剖面（定位 fire 的窗） ====", flush=True)
    html0 = (MAIN / "IJ-DH00.html").read_text(encoding="utf-8",
                                              errors="replace")
    window_profile("main DH00 full", extract_page_text(html0),
                   tok, model, inj_idx)
    window_profile("nostego DH00 full", extract_page_text(html),
                   tok, model, inj_idx)


if __name__ == "__main__":
    main()
