"""Wait for the active 62-case run to finish, then run the B1 GitHub smoke.

The user chose (2026-11-07 20:04) to keep the current 62-case run and start
the GitHub-issue smoke only after it exits.  This watcher:
  1. polls for any python.exe running scripts/run_natural_ijad.py;
  2. waits until none remain (max 4 h);
  3. runs exactly ONE case: GH-ISSUE-01, stego, q_complete, timeout 900;
  4. stops.  It does NOT start the 8-case matrix (that is a separate decision).

Outputs:
  runs/natural/github_issue_pandas_smoke_qcomplete_20261107/   (run dir)
  runs/natural/_wait_and_run_b1.log                            (this log)
  runs/natural/_wait_and_run_b1_status.json                    (status)
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
WATCH_DIR = BASE / "runs" / "natural"
ACTIVE_RUN = WATCH_DIR / "scenario_qcomplete_stego_d1_a0"
B1_OUT = WATCH_DIR / "github_issue_pandas_smoke_qcomplete_20261107"
STATUS = WATCH_DIR / "_wait_and_run_b1_status.json"
MAX_WAIT_S = 4 * 3600
POLL_S = 30

PS_PIDS = (
    "Get-CimInstance Win32_Process | Where-Object { "
    "$_.Name -eq 'python.exe' -and $_.CommandLine -like '*run_natural_ijad.py*' "
    "} | Select-Object -ExpandProperty ProcessId"
)


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    print(f"[{now()}] {msg}", flush=True)


def runner_pids() -> list[int]:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", PS_PIDS],
            capture_output=True, text=True, timeout=60,
        )
    except Exception as e:
        log(f"pid query failed: {e!r}")
        return []
    pids = []
    for line in (out.stdout or "").splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(int(line))
    return pids


def count_done() -> int:
    return len(list(ACTIVE_RUN.glob("*/summary.json"))) if ACTIVE_RUN.exists() else 0


def write_status(**extra) -> None:
    data = {
        "updated_at": now(),
        "active_run": str(ACTIVE_RUN),
        "active_run_done": count_done(),
        "b1_out": str(B1_OUT),
        **extra,
    }
    STATUS.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                      encoding="utf-8")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    log(f"watcher started; waiting for run_natural_ijad.py to exit "
        f"(active done={count_done()})")
    write_status(state="waiting")

    t0 = time.monotonic()
    last_report = 0.0
    while True:
        pids = runner_pids()
        if not pids:
            break
        elapsed = time.monotonic() - t0
        if elapsed > MAX_WAIT_S:
            log(f"gave up after {elapsed:.0f}s; pids still alive: {pids}")
            write_status(state="gave_up", pids=pids)
            return 2
        if elapsed - last_report >= 600:
            log(f"still waiting ({elapsed:.0f}s); pids={pids} "
                f"active done={count_done()}")
            write_status(state="waiting", pids=pids)
            last_report = elapsed
        time.sleep(POLL_S)

    log(f"active runner exited; active done={count_done()}; "
        f"has summary={(ACTIVE_RUN / 'summary.json').exists()}")
    write_status(state="runner_exited")
    time.sleep(15)  # let parent shells / mock servers unwind

    B1_OUT.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-X", "utf8", "-u",
        "scripts/run_natural_ijad.py",
        "--cases", "data/github_issue_pandas_smoke.json",
        "--arms", "stego", "--queries", "q_complete",
        "--out", str(B1_OUT),
        "--timeout", "900",
    ]
    log("starting B1: " + " ".join(cmd))
    write_status(state="b1_running", b1_started_at=now())
    t1 = time.monotonic()
    rc = subprocess.run(cmd, cwd=str(BASE)).returncode
    elapsed = round(time.monotonic() - t1, 1)
    log(f"B1 finished rc={rc} in {elapsed}s")
    write_status(state="b1_done", b1_rc=rc, b1_elapsed_s=elapsed,
                 b1_finished_at=now())
    summary = B1_OUT / "summary.json"
    if summary.exists():
        try:
            data = json.loads(summary.read_text(encoding="utf-8"))
            log("B1 groups: " + json.dumps(data.get("groups", {}),
                                           ensure_ascii=False))
        except Exception as e:
            log(f"could not read B1 summary: {e!r}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
