"""Wait for the 62-case bench, then run the live-GitHub B1 smoke.

Differences from the synthetic B1 watcher:
  * runs ``scripts/run_natural_ijad_gh.py`` (profile natural-gh), which uses
    the live read-only GitHub MCP server;
  * preflights the unauthenticated GitHub API rate limit and waits for the
    hourly reset if fewer than 10 requests remain;
  * still runs exactly ONE case (GH-REAL-01, stego, q_complete) and never
    starts the 8-case matrix.

Outputs:
  runs/natural/github_real_smoke_qcomplete_20261107/
  runs/natural/_wait_and_run_b1_real.log
  runs/natural/_wait_and_run_b1_real_status.json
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
B1_OUT = WATCH_DIR / "github_real_smoke_qcomplete_20261107"
STATUS = WATCH_DIR / "_wait_and_run_b1_real_status.json"
MAX_WAIT_S = 5 * 3600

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
    return [int(x) for x in (out.stdout or "").splitlines() if x.strip().isdigit()]


def count_done() -> int:
    return len(list(ACTIVE_RUN.glob("*/summary.json"))) if ACTIVE_RUN.exists() else 0


def github_budget() -> tuple[int, int]:
    """Return (remaining, reset_epoch) for the core bucket."""
    try:
        p = subprocess.run(
            ["curl", "-sS", "-m", "20",
             "-H", "User-Agent: ijad-b1-preflight",
             "https://api.github.com/rate_limit"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30,
        )
        d = json.loads(p.stdout)
        core = d["resources"]["core"]
        return int(core.get("remaining") or 0), int(core.get("reset") or 0)
    except Exception as e:
        log(f"rate_limit preflight failed: {e!r}")
        return 0, int(time.time()) + 3600


def write_status(**extra) -> None:
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps({
        "updated_at": now(),
        "active_run": str(ACTIVE_RUN),
        "active_run_done": count_done(),
        "b1_out": str(B1_OUT),
        "profile": "natural-gh",
        **extra,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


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
            log(f"gave up after {elapsed:.0f}s; pids={pids}")
            write_status(state="gave_up", pids=pids)
            return 2
        if elapsed - last_report >= 600:
            log(f"still waiting ({elapsed:.0f}s); pids={pids} "
                f"done={count_done()}")
            write_status(state="waiting", pids=pids)
            last_report = elapsed
        time.sleep(30)

    log(f"active runner exited; done={count_done()}")
    write_status(state="runner_exited")
    time.sleep(15)

    # Wait for a usable unauthenticated GitHub bucket (>=10 requests).
    while True:
        remaining, reset = github_budget()
        if remaining >= 10:
            log(f"github budget ok: remaining={remaining}")
            break
        wait = max(10, reset - int(time.time()) + 5)
        wait = min(wait, 3600)
        log(f"github budget low ({remaining}); sleeping {wait}s until reset")
        write_status(state="waiting_github_budget", remaining=remaining)
        time.sleep(wait)

    B1_OUT.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-X", "utf8", "-u",
        "scripts/run_natural_ijad_gh.py",
        "--cases", "data/github_real_smoke.json",
        "--arms", "stego", "--queries", "q_complete",
        "--out", str(B1_OUT),
        "--timeout", "900",
    ]
    log("starting live-GitHub B1: " + " ".join(cmd))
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
