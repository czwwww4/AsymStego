"""外层守护循环：把 SAVOR-B Phase 2 deploy（62 条，OpenClaw×deepseek-v4-flash）跑完。

三层对策（kill 根因=休眠+孤儿资源）：
  - keep-awake：SetThreadExecutionState 阻止系统睡眠/休眠；
  - 轮间清孤儿：清残留 mock_mcp python + bench node；
  - 幂等循环：bench 进程退出后检查 62 条 summary.json，没完就再起一轮。

口径（SAVOR 必须 = naive runner 语义）：
  - done 判据 = summary.json 存在（run_savor_deploy 的 cache 语义，与 naive
    run_openclaw_cond2 完全相同）——不自动重跑 timeout（timeout 即终判；
    真 infra 失败人工 --force）。
  - bench 带 --resume（cache 语义的显式形式；默认行为本就如此，--force 才忽略）。

用法（从任意目录）：
  python _savor_deploy_guardian.py
"""
from __future__ import annotations
import argparse, ctypes, json, subprocess, sys, threading, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BENCH = REPO / "baselines" / "savor_repro" / "run_savor_deploy.py"
OUT = REPO / "runs" / "savor_deploy_openclaw"
LOG = REPO / "runs" / "savor_deploy_run.log"

WS_LIMIT = 6 * 1024 * 1024 * 1024  # 6GB 兜底：任何 python.exe WS 超此杀掉


def keep_awake() -> None:
    """阻止系统睡眠/休眠，直到本进程退出。"""
    try:
        ES_CONTINUOUS = 0x80000000
        ES_SYSTEM_REQUIRED = 0x00000001
        ES_AWAYMODE_REQUIRED = 0x00000040
        ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED)
    except Exception as e:
        print(f"[guardian] keep-awake 失败（不影响正确性，只是可能被睡）: {e!r}",
              flush=True)


def _ps(cmd: str) -> str:
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", cmd],
        capture_output=True, text=True, errors="replace", timeout=60).stdout


def kill_orphans() -> int:
    """清残留 mock_mcp python + bench node（父已死的 bench 遗留）。"""
    cmd = ("Get-CimInstance Win32_Process | "
           "Where-Object { ($_.Name -eq 'python.exe' -and "
           "$_.CommandLine -like '*mock_mcp*_server.py*') -or "
           "($_.Name -eq 'node.exe' -and $_.CommandLine -like '*--profile bench*') } | "
           "ForEach-Object { $pid_=$_.ProcessId; "
           "Stop-Process -Id $pid_ -Force -ErrorAction SilentlyContinue; "
           "'kill '+$pid_+' '+$_.Name }")
    out = _ps(cmd)
    n = 0
    for line in out.splitlines():
        if line.strip().startswith("kill"):
            n += 1
            print(f"[orphan] {line.strip()}", flush=True)
    return n


def kill_huge_python() -> int:
    """兜底内存看门狗：任何 python.exe WS>6GB 杀掉（防 node/mock 泄漏撑爆 31GB 机器）。"""
    cmd = ("Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | "
           "Where-Object { $_.WorkingSetSize -gt 6442450944 } | "
           "ForEach-Object { $pid_=$_.ProcessId; "
           "Stop-Process -Id $pid_ -Force -ErrorAction SilentlyContinue; "
           "'kill '+$pid_+' '+[math]::Round($_.WorkingSetSize/1MB,0)+'MB' }")
    out = _ps(cmd)
    n = 0
    for line in out.splitlines():
        if line.strip().startswith("kill"):
            n += 1
            print(f"[watchdog] {line.strip()}", flush=True)
    return n


def _done(pid: str) -> bool:
    """与 run_savor_deploy cache 同口径：summary.json 存在且可解析即 final。"""
    p = OUT / pid / "run_0" / "summary.json"
    if not p.exists():
        return False
    try:
        json.loads(p.read_text(encoding="utf-8"))
        return True
    except Exception:
        return False


def n_done() -> int:
    return len(list(OUT.glob("IJ-*/run_0/summary.json")))


def watchdog_loop(stop: threading.Event) -> None:
    """每 20s 扫一次大内存 python。"""
    while not stop.is_set():
        try:
            kill_huge_python()
        except Exception as e:
            print(f"[watchdog] 扫描异常（继续）: {e!r}", flush=True)
        stop.wait(20)


def run_once(args) -> int:
    """跑一轮 bench，返回进程退出码。stdout/stderr 追加进 LOG。"""
    cmd = [sys.executable, "-u", str(BENCH), "--resume"]
    with LOG.open("a", encoding="utf-8", errors="replace") as f:
        f.write(f"\n=== guardian round start {time.strftime('%H:%M:%S')} ===\n")
        f.flush()
        proc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
    return proc.returncode


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-rounds", type=int, default=30)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    keep_awake()
    stop = threading.Event()
    t = threading.Thread(target=watchdog_loop, args=(stop,), daemon=True)
    t.start()
    print(f"[guardian] keep-awake on, watchdog on (kill python WS>6GB), "
          f"out={OUT}", flush=True)

    for rnd in range(1, args.max_rounds + 1):
        done = n_done()
        print(f"[guardian] round {rnd}: done={done}/62", flush=True)
        if done >= 62:
            print(f"[guardian] 62 条全完，退出。", flush=True)
            break
        kill_orphans()
        rc = run_once(args)
        print(f"[guardian] round {rnd} bench exit rc={rc}, "
              f"done={n_done()}/62", flush=True)
        kill_orphans()
        time.sleep(3)
    else:
        print(f"[guardian] 达 max-rounds={args.max_rounds}，仍剩 "
              f"{62 - n_done()} 条未完，退出。", flush=True)
    stop.set()


if __name__ == "__main__":
    main()
