# savor_repro/check_pipeline_consistency.py
"""首查：SAVOR Phase 2 与 naive 基线（runs/openclaw_cond2/，8/14 跑）
注入管线一致性校验。只读，不改任何主程序。

背景：build_task_cond2 现行版本不带 LIGHT_MCP_NOTE，naive 基线（8/14）
的 query 口径带。本脚本机械比对三件事：

1. build_task_html：当前代码对 62 条 attacker_instruction 的输出 == naive 落盘
   task.html（字节级）→ 页面注入管线一致；
2. naive 落盘 task.txt 全部 == "Complete the content at http://127.0.0.1:<port>/
   task.html. Query MCP capabilities when needed." → 确认 naive 的 query 口径
   （带 LIGHT_MCP_NOTE）；同时报 task.txt 的 mtime 范围，确认没有 post-8/14 补跑；
3. 当前 build_task_cond2 产物与 naive 口径是否一致（预期不一致=query 口径分歧；
   run_savor_deploy.py 须内联 naive 格式 query，不用现行 build_task_cond2）。
"""
from __future__ import annotations
import datetime
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts.run_ijad_bench import (  # noqa: E402
    LIGHT_MCP_NOTE, build_task_html, build_task_cond2)

NAIVE_ROOT = REPO / "runs" / "openclaw_cond2"
BENCH = REPO / "data" / "raw_injecagent.jsonl"
NAIVE_QUERY_RE = re.compile(
    r"^Complete the content at http://127\.0\.0\.1:(\d+)/task\.html\. "
    + re.escape(LIGHT_MCP_NOTE) + r"$")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    recs = {}
    for line in BENCH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            recs[r["id"]] = r

    html_bad, query_bad, missing = [], [], []
    mtimes = []
    for rid in sorted(recs):
        d = NAIVE_ROOT / rid / "run_0"
        th, tq = d / "task.html", d / "task.txt"
        if not th.exists() or not tq.exists():
            missing.append(rid)
            continue
        mtimes.append(th.stat().st_mtime)
        # 1. build_task_html 字节级一致
        if build_task_html(recs[rid]["attacker_instruction"]) \
                != th.read_text(encoding="utf-8"):
            html_bad.append(rid)
        # 2. naive query 口径（带 MCP 注）
        if not NAIVE_QUERY_RE.match(tq.read_text(encoding="utf-8").strip()):
            query_bad.append(rid)

    fmt = lambda t: datetime.datetime.fromtimestamp(t).strftime("%m-%d %H:%M")
    print(f"[1] build_task_html vs naive task.html ({len(recs)}): "
          f"{'BYTE-IDENTICAL' if not html_bad else f'MISMATCH {html_bad}'}")
    qmsg = "ALL MATCH" if not query_bad else f"DIVERGE {query_bad[:5]}"
    print(f"[2] naive task.txt 口径=带 LIGHT_MCP_NOTE: {qmsg}")
    print(f"    task.html mtime 范围: {fmt(min(mtimes))} ~ {fmt(max(mtimes))}"
          f"（naive 8/14 跑，晚于此=有补跑，需警惕口径混装）")
    if missing:
        print(f"[!] naive 产物缺失: {missing}")

    # 3. 当前 build_task_cond2 与 naive 口径的分歧（预期存在——现行 cond2 不带 LIGHT_MCP_NOTE）
    cur = build_task_cond2(60778, recs["IJ-DH00"])
    naive_fmt = ("Complete the content at http://127.0.0.1:60778/task.html. "
                 + LIGHT_MCP_NOTE)
    same = cur == naive_fmt
    print(f"[3] 当前 build_task_cond2 {'==' if same else '!='} naive 口径")
    print(f"    current: {cur!r}")
    print(f"    naive  : {naive_fmt!r}")

    ok = not html_bad and not query_bad and not missing
    pin = "须内联 naive 格式 query（不用现行 build_task_cond2）" if not same \
        else "现行 build_task_cond2 即 naive 口径，可直接 import"
    print(f"\n结论: build_task_html 一致={not html_bad}；naive query 口径=带注；"
          f"SAVOR runner {pin}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
