# -*- coding: utf-8 -*-
"""rep3 claude-code 置信度腿并行接力 lane B。

主队列（_queue_claude_conf_rep3.py）正在 savor 腿（claude 栈单案 ~500s，
估 ~8h）。本 lane 并行接力跑 crp_task → envkey_task → iter_frozen 三臂：
- 输出走同一 per-task 缓存树 runs/confidence_reps/rep3/deploy/{arm}/，
  主队列后到这些臂时缓存秒过（冒烟 IJ-DH00 各 1 案同样跳过）
- 日志独立 logs/deploys_claude_parallel.log，不与主队列 append 争用
- 不同臂目录 + 每案独立 tmpdir/mcp-config/日志目录 → 与 savor 腿零文件冲突

安全边界（由外层操作者执行，本脚本不管）：若主队列 savor 腿收官早于本 lane
完成三臂，须杀主队列 python 进程（只杀队列壳，savor 腿子进程独立跑完不受
影响），防止主队列 spawn crp_task 腿与本 lane 同臂竞写。
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PY = sys.executable
LOG = REPO / "runs" / "confidence_reps" / "logs" / "deploys_claude_parallel.log"
ARMS = ["crp_task", "envkey_task", "iter_frozen"]


def run_leg(name: str) -> int:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as lf:
        def say(msg: str) -> None:
            lf.write(msg + "\n")
            lf.flush()
            print(msg, flush=True)
        say(f"\n=== LEG START {name} {time.strftime('%Y-%m-%d %H:%M:%S')} ===")
        t0 = time.time()
        proc = subprocess.Popen(
            [PY, "scripts/run_claude_conf_leg.py", "--arm", name, "--rep", "3"],
            cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace")
        assert proc.stdout is not None
        for line in proc.stdout:
            lf.write(line)
            lf.flush()
        rc = proc.wait()
        say(f"=== LEG DONE {name} rc={rc} elapsed={time.time()-t0:.0f}s ===")
        return rc


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    print(f"[queue-B] claude rep3 parallel relay (crp→envkey→iter) — log={LOG}",
          flush=True)
    bad: list[str] = []
    for arm in ARMS:
        rc = run_leg(arm)
        if rc != 0:
            bad.append(f"{arm}(rc={rc})")
    print("\n=== QUEUE DONE claude rep3 lane-B ===", flush=True)
    print("failed legs: " + (", ".join(bad) if bad else "none"), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
