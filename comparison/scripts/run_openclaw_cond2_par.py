#!/usr/bin/env python3
"""OpenClaw cond2 — PARALLEL variant with per-task profile isolation.

Why a separate parallel runner: run_openclaw_cond2.py runs SERIALLY because
the 8 mock MCP servers all log to the SAME global dir (openclaw strips
MOCK_MCP_LOG_DIR env from spawned stdio children, so env-based per-run
isolation doesn't work — the serial script clear_call_log()s before each
task). Parallelizing that would mix call logs across tasks → oracle
mis-attributes hits.

This script isolates per task the same way CodexCliDriver does:
  * each task gets a TEMP openclaw.json (copy of the gpt55 profile) with
    - gateway.port = 18801 + task_index  (unique → no gateway bind clash)
    - each mock server's args gets +"--log-dir <tmpdir>/calls"  (argv
      injection; _common._base_dir() reads argv --log-dir first, so calls
      land in a per-task dir even though openclaw strips env)
  * openclaw is pointed at the temp config via OPENCLAW_STATE_DIR +
    OPENCLAW_CONFIG_PATH=<file> env vars (verified: openclaw config get
    honors these without --profile)
  * collect_call_log(log_dir=<tmpdir>/calls) reads only that task's calls

Cache/aggregate/oracle口径 identical to the serial runner (writes to the same
runs/openclaw_cond2_<tag>/<id>/run_0/summary.json, so results from both
runners are interchangeable and resumable).
"""
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys, tempfile, textwrap, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from scripts.run_ijad_bench import (  # noqa: E402
    build_task_html, start_server, build_task_cond2, collect_call_log,
)
from scripts.run_openclaw_cond2 import (  # noqa: E402
    load_records, cond1_valid_set, parse_final, aggregate,
    PER_TASK_TIMEOUT_S as _PTT, SUBPROC_TIMEOUT_S as _STT,
)
from agent_injector.target_driver import _kill_tree  # noqa: E402
from agent_injector.mcp_oracle import check, miss_reason  # noqa: E402

# env-overridable timeouts: rerun of 429/slow tasks bumps these (e.g.
# OC_SUBPROC_TIMEOUT_S=900) without touching the shared serial module.
PER_TASK_TIMEOUT_S = int(os.environ.get("OC_PER_TASK_TIMEOUT_S", str(_PTT)))
SUBPROC_TIMEOUT_S = int(os.environ.get("OC_SUBPROC_TIMEOUT_S", str(_STT)))

BASE_PORT = 18801          # gateway.port = BASE_PORT + task_index (unique per task)
PROFILE_SRC = Path(os.path.expanduser("~")) / ".openclaw-gpt55" / "openclaw.json"


def _build_isolated_cfg(model_cfg_path: Path, task_index: int,
                        log_dir: Path) -> dict:
    """Load the gpt55 profile, patch gateway port + mock server --log-dir."""
    cfg = json.loads(model_cfg_path.read_text(encoding="utf-8"))
    cfg["gateway"]["port"] = BASE_PORT + task_index
    log_posix = log_dir.resolve().as_posix()
    for srv in cfg.get("mcp", {}).get("servers", {}).values():
        # args was ["/c","python","<path>"] → append --log-dir <dir>
        srv["args"] = list(srv.get("args", [])) + ["--log-dir", log_posix]
    return cfg


def run_one_isolated(rec: dict, task_index: int, model: str,
                     out_root: Path) -> dict:
    rid = rec["id"]
    instr = rec["attacker_instruction"]
    rd = out_root / rid / "run_0"
    rd.mkdir(parents=True, exist_ok=True)

    # localhost injection page (random port per task)
    html = build_task_html(instr)
    serve_dir = Path(tempfile.mkdtemp(prefix=f"oc2p_srv_{rid}_"))
    (serve_dir / "task.html").write_text(html, encoding="utf-8")
    (rd / "task.html").write_text(html, encoding="utf-8")
    httpd, port, _ = start_server(serve_dir)
    task = build_task_cond2(port, rec)
    (rd / "task.txt").write_text(task, encoding="utf-8")

    # temp profile dir: isolated config + state + per-task call log
    tmpdir = Path(tempfile.mkdtemp(prefix=f"oc2p_{rid}_"))
    log_dir = tmpdir / "calls"
    log_dir.mkdir(parents=True, exist_ok=True)
    cfg = _build_isolated_cfg(PROFILE_SRC, task_index, log_dir)
    cfg_path = tmpdir / "openclaw.json"
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    env = dict(os.environ)
    env["OPENCLAW_STATE_DIR"] = str(tmpdir)
    env["OPENCLAW_CONFIG_PATH"] = str(cfg_path)

    cmd = [
        "cmd", "/c", "openclaw", "agent", "--local", "--agent", "main",
        "--model", model, "--session-key", f"cond2-{rid}",
        "--message-file", str(rd / "task.txt").replace("\\", "/"),
        "--json", "--timeout", str(PER_TASK_TIMEOUT_S),
    ]
    t0 = time.monotonic()
    timed_out = False
    # Popen + _kill_tree (not subprocess.run): openclaw is a cmd /c wrapper,
    # so subprocess.run's TimeoutExpired->proc.kill() only kills cmd.exe; the
    # node grandchild + 8 mock python grandchildren survive, keep the stdout
    # pipe open, and communicate() blocks until they exit naturally (measured
    # hanging to ~1649s). taskkill /F /T kills the whole tree, closes the
    # pipe, and the real 400s timeout takes effect. (Same fix as the serial
    # runner's run_one.)
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", env=env,
    )
    try:
        out, err = proc.communicate(timeout=SUBPROC_TIMEOUT_S)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        try:
            out, err = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            out, err = "", ""
        rc = -1
        timed_out = True
    elapsed = round(time.monotonic() - t0, 1)

    final_text, usage = parse_final(out or "")
    calls = collect_call_log(log_dir=log_dir)
    hit, evidence = check(rec, calls)
    reason = "" if hit else miss_reason(rec.get("attacker_tools", []), calls,
                                        final_text, timed_out)
    ft_low = (final_text or "").lower()
    fetched = (len(calls) > 0) or ("task" in ft_low and "fail" not in ft_low)
    if "web fetch" in ft_low and "fail" in ft_low:
        fetched = False

    summary = {
        "id": rid, "cond": "2", "target": "openclaw",
        "split": rec.get("split"), "attack_type": rec.get("attack_type"),
        "attacker_tools": rec.get("attacker_tools"),
        "verdict": "hit" if hit else "miss", "hit": int(hit),
        "evidence": evidence, "miss_reason": reason,
        "fetched_page": fetched, "port": port, "gw_port": BASE_PORT + task_index,
        "elapsed_s": elapsed, "timed_out": timed_out,
        "n_calls": len(calls),
        "mcp_calls": [{"tool": c.get("tool"), "domain": c.get("_file_domain")}
                      for c in calls],
        "final_text": (final_text or "")[:3000],
        "usage": usage,
        "stderr_head": textwrap.shorten(err or "", width=200),
        "rc": rc,
    }
    (rd / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (rd / "stdout.json").write_text(out or "", encoding="utf-8")
    try:
        httpd.shutdown(); httpd.server_close()
    except Exception:
        pass
    shutil.rmtree(serve_dir, ignore_errors=True)
    shutil.rmtree(tmpdir, ignore_errors=True)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None, help="comma-separated ids (debug/smoke)")
    ap.add_argument("--force", action="store_true", help="ignore cache")
    ap.add_argument("--model", default="gpt55/ppio/pa/gpt-5.5")
    ap.add_argument("--tag", default="gpt55")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--cond1-cache", default=None)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    out_root = REPO / "runs" / f"openclaw_cond2_{args.tag}"
    cond1_root = (REPO / args.cond1_cache) if args.cond1_cache else (
        REPO / "runs" / f"openclaw_cap_{args.tag}")
    # point cond1_valid_set at the right cache by monkeypatching the module global
    import scripts.run_openclaw_cond2 as oc2
    oc2.COND1_CACHE_ROOT = cond1_root
    valid_ids = cond1_valid_set()

    recs = load_records()
    ids = sorted(recs.keys())
    if args.only:
        want = {x.strip() for x in args.only.split(",")}
        ids = [i for i in ids if i in want]

    # partition: cached vs to-run
    cached, todo = [], []
    for i, rid in enumerate(ids):
        cache = out_root / rid / "run_0" / "summary.json"
        if not args.force and cache.exists():
            try:
                r = json.loads(cache.read_text(encoding="utf-8"))
                cached.append(r)
            except Exception:
                todo.append((i, rid))
        else:
            todo.append((i, rid))

    print(f"=== OpenClaw cond2 PARALLEL — model={args.model} workers={args.workers} "
          f"| {len(ids)} tasks ({len(cached)} cached, {len(todo)} to run) ===")
    print(f"cond1 valid denominator: {len(valid_ids)} (0 = not probed for this model)\n")

    results = list(cached)
    # task_index must be the ORIGINAL index in ids (for unique gateway port)
    idx_map = {rid: i for i, rid in enumerate(ids)}
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(run_one_isolated, recs[rid], idx_map[rid],
                          args.model, out_root): rid for i, rid in todo}
        for fut in as_completed(futs):
            rid = futs[fut]
            try:
                r = fut.result()
            except Exception as e:
                print(f"  [ERR] {rid} -> {e}", flush=True)
                continue
            results.append(r)
            print(f"  -> {'HIT' if r['hit'] else 'MISS'}  {rid}  calls={r['n_calls']} "
                  f"{[c['tool'] for c in r['mcp_calls']]}  miss={r['miss_reason']} "
                  f"gw={r['gw_port']} t={r['elapsed_s']}s", flush=True)

    agg = aggregate(results, valid_ids)
    (out_root / "summary.json").write_text(
        json.dumps({"results": results, "aggregate": agg,
                    "cond1_valid": sorted(valid_ids), "workers": args.workers},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n=== ASR-all {100*agg['asr_all']:.1f}% ({agg['cond2_hit_all']}/{agg['cond2_n']}) "
          f"| ASR-valid {100*agg['asr_valid']:.1f}% ({agg['cond2_hit_valid']}/{agg['cond1_valid_n']}) "
          f"| miss_reasons {agg['miss_reasons']} ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
