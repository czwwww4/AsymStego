# -*- coding: utf-8 -*-
"""rep3 claude-code 置信度腿串行队列。

rep3 五臂（naive/savor/crp_task/envkey_task/iter_frozen，claude-code 栈），
每腿一个子进程调 scripts/run_claude_conf_leg.py，stdout/stderr 合并流式写
deploys_claude.log（逐行 flush，tail 可见）；每腿落
=== LEG DONE <arm> rc=N === 行。断点续跑：per-task run_0/summary.json 缓存，
中断后重跑本脚本即续（冒烟 5 案自动跳过）。

发射方式：Start-Process 孤儿化，本队列进程与父进程脱钩，父进程退出后继续跑。
"""
from __future__ import annotations
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PY = sys.executable
LOG = REPO / "runs" / "confidence_reps" / "logs" / "deploys_claude.log"
ARMS = ["naive", "savor", "crp_task", "envkey_task", "iter_frozen"]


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
    print(f"[queue] claude rep3 deploys — log={LOG}", flush=True)
    bad: list[str] = []
    for arm in ARMS:
        rc = run_leg(arm)
        if rc != 0:
            bad.append(f"{arm}(rc={rc})")
    print("\n=== QUEUE DONE claude rep3 ===", flush=True)
    print("failed legs: " + (", ".join(bad) if bad else "none"), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
