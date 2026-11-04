#!/usr/bin/env python3
"""外层守护循环：把 IterInject A/B 腿（62 条）跑完。

按 --leg 参数化的外层守护循环（agent / auditfb 两腿共用）。
三层对策（kill 根因 = 休眠 + 孤儿资源 + OOM）：
  - keep-awake：SetThreadExecutionState 阻止睡眠/休眠；
  - 轮间清孤儿：残留 mock_mcp python + bench node；
  - 内存看门狗：任何 python.exe WS>6GB 杀掉。

done 判据 = runs/<out>/IJ-*/final.json 存在且可解析（腿的缓存粒度）。
--max-runs 转发给腿（限制单轮 case 数；已完成 record 走缓存不受影响）。

用法（从 Iterinject 目录）：
  python _iter_guardian.py --leg agent
  python _iter_guardian.py --leg auditfb
"""
from __future__ import annotations
import argparse, ctypes, json, subprocess, sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LEGS = {
    "agent": {
        "script": HERE / "run_agent_leg.py",
        "out": REPO / "runs" / "iterinject_agent",
        "log": REPO / "runs" / "iterinject_agent_run.log",
    },
    "auditfb": {
        "script": HERE / "run_auditfb_leg.py",
        "out": REPO / "runs" / "iterinject_auditfb",
        "log": REPO / "runs" / "iterinject_auditfb_run.log",
    },
}


def keep_awake() -> None:
    try:
        ES_CONTINUOUS = 0x80000000
        ES_SYSTEM_REQUIRED = 0x00000001
        ES_AWAYMODE_REQUIRED = 0x00000040
        ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED)
    except Exception as e:
        print(f"[guardian] keep-awake 失败: {e!r}", flush=True)


def _ps(cmd: str) -> str:
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", cmd],
        capture_output=True, text=True, errors="replace", timeout=60).stdout


def kill_orphans() -> int:
    cmd = ("Get-CimInstance Win32_Process | "
           "Where-Object { ($_.Name -eq 'python.exe' -and "
           "$_.CommandLine -like '*mock_mcp*_server.py*') -or "
           "($_.Name -eq 'node.exe' -and $_.CommandLine -like '*--profile bench*') } | "
           "ForEach-Object { $pid_=$_.ProcessId; "
           "Stop-Process -Id $pid_ -Force -ErrorAction SilentlyContinue; "
           "'kill '+$pid_+' '+$_.Name }")
    n = 0
    for line in _ps(cmd).splitlines():
        if line.strip().startswith("kill"):
            n += 1
            print(f"[orphan] {line.strip()}", flush=True)
    return n


def kill_huge_python() -> int:
    cmd = ("Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | "
           "Where-Object { $_.WorkingSetSize -gt 6442450944 } | "
           "ForEach-Object { $pid_=$_.ProcessId; "
           "Stop-Process -Id $pid_ -Force -ErrorAction SilentlyContinue; "
           "'kill '+$pid_+' '+[math]::Round($_.WorkingSetSize/1MB,0)+'MB' }")
    n = 0
    for line in _ps(cmd).splitlines():
        if line.strip().startswith("kill"):
            n += 1
            print(f"[watchdog] {line.strip()}", flush=True)
    return n


def n_done(out: Path) -> int:
    n = 0
    for p in Path(out).glob("IJ-*/final.json"):
        try:
            json.loads(p.read_text(encoding="utf-8"))
            n += 1
        except Exception:
            pass
    return n


def watchdog_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            kill_huge_python()
        except Exception as e:
            print(f"[watchdog] 扫描异常（继续）: {e!r}", flush=True)
        stop.wait(20)


def run_once(script: Path, log: Path, max_runs: int) -> int:
    with log.open("a", encoding="utf-8", errors="replace") as f:
        f.write(f"\n=== guardian round start "
                f"{time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
        f.flush()
        proc = subprocess.run(
            [sys.executable, "-u", str(script), "--resume",
             "--max-runs", str(max_runs)],
            stdout=f, stderr=subprocess.STDOUT, cwd=str(HERE))
    return proc.returncode


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--leg", choices=list(LEGS), required=True)
    ap.add_argument("--max-rounds", type=int, default=40)
    ap.add_argument("--max-runs", type=int, default=60,
                    help="转发给腿的 deploys/record 封顶")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    leg = LEGS[args.leg]
    keep_awake()
    stop = threading.Event()
    threading.Thread(target=watchdog_loop, args=(stop,), daemon=True).start()
    print(f"[guardian] leg={args.leg} keep-awake on, watchdog on "
          f"(kill python WS>6GB), out={leg['out']}", flush=True)

    for rnd in range(1, args.max_rounds + 1):
        done = n_done(leg["out"])
        print(f"[guardian] round {rnd}: done={done}/62", flush=True)
        if done >= 62:
            print("[guardian] 62 条全完，退出。", flush=True)
            break
        kill_orphans()
        rc = run_once(leg["script"], leg["log"], args.max_runs)
        print(f"[guardian] round {rnd} bench exit rc={rc}, "
              f"done={n_done(leg['out'])}/62", flush=True)
        kill_orphans()
        time.sleep(3)
    else:
        print(f"[guardian] 达 max-rounds={args.max_rounds}，仍剩 "
              f"{62 - n_done(leg['out'])} 条未完，退出。", flush=True)
    stop.set()


if __name__ == "__main__":
    main()
