"""主实验复跑 · 9/17：openclaw×DeepSeek-V4-Flash stego-landing
62 条再跑两遍（rep2/rep3；8/26 原腿 = rep1，56/62=90.3%，runs/openclaw_stego_landing）。

端点：走 SiliconFlow 校准栈（deepseek-ai/DeepSeek-V4-Flash，与主实验同一 V4）。
原 runner MODEL="deepseek/deepseek-v4-flash" 指向官方 provider → 本驱动 import 后
call-time 覆写（原 runner 文件不动，沿用既有 patch 模式）。

覆写三件：
  1. sl.MODEL → "siliconflow/deepseek-ai/DeepSeek-V4-Flash"
  2. sl._kill_orphans → 父进程感知版（原版通配杀 mock_mcp/*_server.py，会误杀本机
     经 .mcp.json 挂的同名 mock 进程）
  3. sl._OC_INFRA_RE → 加 402/billing 签名（landing 原版无 billing 模式，402 须
     归类 infra 而非 no_action）

其余与 8/26 逐点一致：cover 复用 codex_v5（SRC_RUN）、query=complete、900s per-task、
45s cooldown、3 attempts、判定口径（check_write/子序列/log_writes + mtime 过滤）、
notes 归档。session-key 每 rep 重掷 RUN_NONCE（nonce 是模块级常量，不重掷会复用
上轮 key）。

守护自含：keep-awake（SetThreadExecutionState）+ 内存看门狗（python WS>6GB 杀，
见 --no-watchdog）+ --resume 幂等。launcher cmd 循环重入本驱动。

每 case 的 summary.json 落盘后补 provenance（target→@siliconflow、endpoint、
replicate、runner）；verdict 类字段一字不动。

基建熔断：连续 ≥4 条 infra 零产出（api_error/timeout/runner_error）→ 写
openclaw_stego_landing_reps/_ABORT 标记 + exit 2 大声中止（launcher 见标记停止
重启；恢复后 --clear-abort + --resume 续跑，api_error 的 already_done=False 自动
重跑，hit/真 miss 缓存不重烧）。启动硬校验：HTTPS_PROXY 必须指向 127.0.0.1:18744
（SiliconFlow 路由必须走本地隧道）+ 隧道端口活 + 无 abort 标记。

用法（从仓库根，经 runs/_stego_landing_rep_driver.cmd 或手动设 HTTPS_PROXY）：
  python scripts/run_stego_landing_replicates.py --probe          # 路由探针
  python scripts/run_stego_landing_replicates.py --selfcheck      # 全预检
  python scripts/run_stego_landing_replicates.py --smoke IJ-DH00  # 冒烟(throwaway)
  python scripts/run_stego_landing_replicates.py --resume         # rep2→rep3 全量
  python scripts/run_stego_landing_replicates.py --stats-only     # 只出三跑汇总
"""
from __future__ import annotations
import argparse, ctypes, json, os, re, socket, subprocess, sys, threading, time
import urllib.request, urllib.error, uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import run_stego_landing_openclaw as sl  # noqa: E402

SF_MODEL = "siliconflow/deepseek-ai/DeepSeek-V4-Flash"
OFFICIAL_MODEL = "deepseek/deepseek-v4-flash"   # 官方 provider 路由
VOLC_MODEL = "gateway/volcengine_maas/deepseek-v4-flash"   # gateway 网关的
# volcengine MaaS 托管路由（通道前缀 load-bearing，无静默回退）

# 双端点分段（ENDPOINTS：sf / official）。per-case provenance（endpoint 字段）把
# SF/official 分段记账，rep2 内部即可做 A/B 对照：两段命中率一致 → 端点差异
# 对本腿无影响。
ENDPOINTS = {
    "sf": {
        "model": SF_MODEL, "provider": "siliconflow",
        "url": "https://api.siliconflow.cn/v1/chat/completions",
        "tunnel": True,
        "label": "openclaw(deepseek-v4-flash@siliconflow)",
        "endpoint": ("https://api.siliconflow.cn/v1 "
                     "(local CONNECT tunnel 127.0.0.1:18744, scripts/_sf_tunnel_proxy.py)"),
    },
    "official": {
        "model": OFFICIAL_MODEL, "provider": "deepseek",
        "url": "https://api.deepseek.com/v1/chat/completions",
        "tunnel": False,
        "label": "openclaw(deepseek-v4-flash@official)",
        "endpoint": "https://api.deepseek.com (hosts pin 182.40.68.184, direct)",
    },
    "volc": {
        "model": VOLC_MODEL, "provider": "gateway",
        "url": "http://llm-gateway.example/v1/chat/completions",
        "tunnel": False,
        "label": "openclaw(deepseek-v4-flash@volcengine_maas/gateway)",
        "endpoint": ("http://llm-gateway.example/v1 (gateway direct; "
                     "volcengine MaaS-hosted deepseek-v4-flash)"),
    },
}
ACTIVE = ENDPOINTS["sf"]    # main() 按 --endpoint 覆写（默认 sf = 不改既有行为）
OUT_ROOT = REPO / "runs"
REPS_DIR = OUT_ROOT / "openclaw_stego_landing_reps"      # 驱动元数据/标记/三跑汇总
SMOKE_DIR = OUT_ROOT / "_stego_landing_rep_smoke"        # 冒烟 throwaway，不算数
REP1_DIR = OUT_ROOT / "openclaw_stego_landing"           # 8/26 原腿（只读）
ABORT_MARKER = REPS_DIR / "_ABORT"
DEFAULT_REPS = (2, 3)
BILLING_TRIP = 4          # 连续 infra 零产出熔断阈值
INFRA_REASONS = {"api_error", "timeout", "runner_error"}
MAX_SWEEPS = 3            # 尾部 sweep 轮数上限（墙截案重掷，仍墙则留 honest miss）

# openclaw 内部超时签名（agent/embedded）：超时后进程干净退出（rc=0、timed_out
# 不置位）且常带错误 final_text → run_one 判 no_action 被 already_done 缓存成
# 终态 miss（实为超时）。重分类 timeout → already_done=False → sweep 轮自动重掷。
_EMBEDDED_TIMEOUT_RE = re.compile(
    r"embedded run timeout|embedded run failover[^\n]*reason=timeout")


def _pending_cases(rep: int) -> list:
    """rep 的非终态案（already_done=False：墙截 timeout / api_error /
    runner_error / 中断无 summary）。sweep 轮据此重掷。"""
    d = rep_out_dir(rep)
    return [p for p in sl.list_cases(None) if not sl.already_done(d, p)]
N_CASES = 62
PROXY_URL = "http://127.0.0.1:18744"

# landing 原版 _OC_INFRA_RE + 402/billing 签名
_OC_INFRA_RE_SF = re.compile(
    r"LLM request failed|browser failed|gateway closed|abnormal closure|"
    r"gateway not yet ready|gateway crashed|"
    r"billing error|insufficient balance|out of credits|"
    r"402 Insufficient|returned a billing error|"
    r"402 status code|reason=billing",
    re.IGNORECASE)

# 栈占用预检：其他实验 runner + bench node（不含 run_audit_replicates——那是纯
# API 调用审计轨，不碰 openclaw/mock/workspace，9/17 与本腿并行无冲突）
_BUSY_RE = (r"agentic_audit_full|_agentic_budget_guardian|tslottery_run|"
            r"tslottery_cipher_run|tslottery_cipher_note_exec|"
            r"run_openclaw_note_exec|run_stego_landing_openclaw|"
            r"run_query_ladder|run_note_reaudit|run_ijad_bench")


def rep_out_dir(rep: int) -> Path:
    return OUT_ROOT / f"openclaw_stego_landing_rep{rep}"


def keep_awake() -> None:
    """阻止系统睡眠/休眠，直到本进程退出（guardian 同款）。"""
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(
            0x80000000 | 0x00000001 | 0x00000040)
    except Exception as e:
        print(f"[rep-driver] keep-awake 失败（不影响正确性）: {e!r}", flush=True)


def _ps(cmd: str, timeout: int = 60) -> str:
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", cmd],
        capture_output=True, text=True, errors="replace", timeout=timeout).stdout


def kill_huge_python() -> int:
    """内存看门狗：任何 python.exe WS>6GB 杀（防泄漏撑爆 31GB 机器；guardian 同款）。"""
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


def watchdog_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            kill_huge_python()
        except Exception as e:
            print(f"[watchdog] 扫描异常（继续）: {e!r}", flush=True)
        stop.wait(20)


def _parent_aware_kill_orphans() -> None:
    """覆写 sl._kill_orphans：bench 血统孤儿照杀，但放过「父进程活着且不是 bench
    node」的 mock——那是本机其他会话经项目 .mcp.json 挂的同名
    mock_mcp/*_server.py 工具进程。判定快照先行，bench node 的 mock
    子进程一并入杀集；父已死的真孤儿入杀集。"""
    ps = (
        "$ps = Get-CimInstance Win32_Process | "
        "Where-Object { ($_.Name -eq 'python.exe' -and $_.CommandLine -like '*mock_mcp*_server.py*') "
        "-or ($_.Name -eq 'node.exe' -and ($_.CommandLine -like '*--profile bench*' "
        "-or $_.CommandLine -like '*openclaw*')) }; "
        "$all = Get-CimInstance Win32_Process | Select-Object -ExpandProperty ProcessId; "
        "foreach ($p in $ps) { "
        "$pa = if ($all -contains $p.ParentProcessId) {1} else {0}; "
        "$nb = if ($p.Name -eq 'node.exe') {1} else {0}; "
        "Write-Output ($p.ProcessId.ToString() + ' ' + $p.ParentProcessId.ToString() "
        "+ ' ' + $pa.ToString() + ' ' + $nb.ToString()) }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=30,
        )
        rows = []
        for line in (out.stdout or "").splitlines():
            parts = line.split()
            if len(parts) == 4 and all(x.isdigit() for x in parts):
                rows.append((int(parts[0]), int(parts[1]),
                             parts[2] == "1", parts[3] == "1"))
        if not rows:
            return
        bench_pids = {pid for pid, _ppid, _pa, is_node in rows if is_node}
        for pid, ppid, parent_alive, is_node in rows:
            if is_node:
                kill = True                      # bench node 一律杀（残留即杀）
            elif not parent_alive:
                kill = True                      # 父已死 = 真孤儿
            elif ppid in bench_pids:
                kill = True                      # 父是 bench node = bench 血统
            else:
                kill = False                     # 父活着且非 bench = 兄弟会话
            if kill:
                subprocess.run(["taskkill", "/F", "/PID", str(pid), "/T"],
                               capture_output=True, timeout=15)
    except Exception:
        pass    # 与原版一致：清理失败不阻塞主流程


def _patch_provenance(s: dict, rd: Path, rep: int | None) -> dict:
    """run_one 落盘的 summary 补 provenance 字段后回写。verdict 类字段一字不动。"""
    s["target"] = ACTIVE["label"]
    s["endpoint"] = ACTIVE["endpoint"]
    s["provider_model"] = ACTIVE["model"]
    if rep is not None:
        s["replicate"] = rep
    s["runner"] = "run_stego_landing_replicates.py (override driver on run_stego_landing_openclaw.py)"
    (rd / "summary.json").write_text(
        json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    return s


def _endpoint_mix(out_dir: Path) -> dict:
    """扫 per-case summary 的 provider_model 计数——端点分段腿的记账证据。
    （SF 段缓存案保留 siliconflow/...，official 段新案 deepseek/...）"""
    mix: dict[str, int] = {}
    for p in sorted(out_dir.glob("*/run_0/summary.json")):
        try:
            pm = json.loads(p.read_text(encoding="utf-8")).get("provider_model")
        except (OSError, ValueError):
            continue
        if pm:
            mix[pm] = mix.get(pm, 0) + 1
    return mix


def _tunnel_alive() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 18744), timeout=3):
            return True
    except OSError:
        return False


def probe() -> int:
    """路由探针：按 ACTIVE 端点打一发最小 chat completion（key 从 bench
    config 读，不回显）。200=端点活；402=计费问题；401/403=key 问题；其余=网络问题。"""
    cfg = json.loads((Path.home() / ".openclaw-bench" / "openclaw.json")
                     .read_text(encoding="utf-8"))
    if ACTIVE["tunnel"]:
        key = cfg["models"]["providers"]["siliconflow"]["apiKey"]
        op = urllib.request.build_opener(
            urllib.request.ProxyHandler({"https": PROXY_URL}))
        model = ACTIVE["model"].split("/", 1)[1]   # SF 要裸模型名
    else:
        # non-tunnel 端点不止 official（volc=gateway）——按 ACTIVE["provider"]
        # 取 key，不写死 deepseek（发错 provider 的 key → 401 假阴性）
        key = cfg["models"]["providers"][ACTIVE["provider"]]["apiKey"]
        op = urllib.request.build_opener(
            urllib.request.ProxyHandler({}))        # 官方/gateway 直连，绕开任何继承代理
        model = ACTIVE["model"].split("/", 1)[1]   # 通道后的裸名（含 volcengine_maas/ 前缀）
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": "ping"}],
                       "max_tokens": 256, "stream": False}).encode()
    req = urllib.request.Request(
        ACTIVE["url"], data=body,
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json"})
    try:
        r = op.open(req, timeout=60)
        obj = json.loads(r.read().decode("utf-8", "replace"))
        print(f"probe: HTTP {r.status} model={obj.get('model')} "
              f"usage={obj.get('usage', {}).get('total_tokens')} tokens")
        print(f"probe OK: {ACTIVE['provider']} 路由活 "
              f"(served model={obj.get('model')!r})")
        return 0
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        print(f"probe FAIL: HTTP {e.code} {detail}")
        if e.code == 402:
            print(f"REPS ABORTED BILLING: {ACTIVE['provider']} 计费不可用（402）")
        return 2
    except Exception as e:
        hint = ("隧道 127.0.0.1:18744 活着吗？" if ACTIVE["tunnel"]
                else "hosts 钉扎在吗？（182.40.68.184 api.deepseek.com）")
        print(f"probe FAIL: {type(e).__name__} {e}（{hint}）")
        return 2


def selfcheck() -> int:
    # 1) 62 cover 齐
    pids = sl.list_cases(None)
    print(f"selfcheck: covers={len(pids)}")
    if len(pids) != N_CASES:
        print("selfcheck FAILED: cover 数 != 62")
        return 1
    # 2) rep1 原腿可读（只读对照）
    agg1 = json.loads((REP1_DIR / "summary.json").read_text(encoding="utf-8"))
    print(f"selfcheck: rep1(8/26) = {agg1['n_hit']}/{agg1['n_total']} "
          f"= {100*agg1['asr_all']:.1f}%")
    if agg1["n_total"] != N_CASES:
        print("selfcheck FAILED: rep1 原腿 total != 62")
        return 1
    # 3) out 树绝不指向 rep1
    for rep in DEFAULT_REPS:
        if rep_out_dir(rep).resolve() == REP1_DIR.resolve():
            print("selfcheck FAILED: rep out 撞原腿树")
            return 1
    # 4) abort 标记
    if ABORT_MARKER.exists():
        print(f"selfcheck FAILED: 存在 {ABORT_MARKER}——"
              "处理后 --clear-abort --resume 续跑")
        return 1
    # 5) 端点网络前置（SF=隧道；official=直连，hosts 钉扎 + 绝不带代理）
    if ACTIVE["tunnel"]:
        if not _tunnel_alive():
            print("selfcheck FAILED: 隧道 127.0.0.1:18744 不在听——先 detached 起 "
                  "scripts/_sf_tunnel_proxy.py")
            return 1
        if os.environ.get("HTTPS_PROXY") != PROXY_URL:
            print(f"selfcheck FAILED: HTTPS_PROXY={os.environ.get('HTTPS_PROXY')!r} "
                  f"!= {PROXY_URL!r}（SiliconFlow 路由必须走本地隧道）")
            return 1
    else:
        if os.environ.get("HTTPS_PROXY"):
            print(f"selfcheck FAILED: official 端点必须清空 HTTPS_PROXY（当前="
                  f"{os.environ.get('HTTPS_PROXY')!r}）——官方直连，走了隧道会 "
                  "把 api.deepseek.com 也路由进隧道")
            return 1
        hosts = (Path(r"C:\Windows\System32\drivers\etc\hosts")
                 .read_text(encoding="utf-8", errors="replace"))
        if ACTIVE["provider"] == "deepseek" and \
                "182.40.68.184 api.deepseek.com" not in hosts:
            print("selfcheck FAILED: hosts 钉扎缺失（182.40.68.184 "
                  "api.deepseek.com）——直连前必须钉")
            return 1
    if "127.0.0.1" not in (os.environ.get("NO_PROXY") or ""):
        print("selfcheck FAILED: NO_PROXY 未含 127.0.0.1——网关 ws 会被代理"
              "截走 → browser 1006 断连")
        return 1
    print(f"selfcheck: {ACTIVE['provider']} 网络前置过（tunnel={ACTIVE['tunnel']}）")
    # 6) 双发守卫：本驱动无存活实例
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' "
          "-and $_.CommandLine -match 'run_stego_landing_replicates\\.py' } | "
          "Select-Object -ExpandProperty ProcessId")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                         capture_output=True, text=True, timeout=20)
    alive = [int(l.strip()) for l in (out.stdout or "").splitlines()
             if l.strip().isdigit() and int(l.strip()) != os.getpid()]
    print(f"selfcheck: 复跑 runner 存活 = {alive or '无'}")
    if alive:
        print("selfcheck FAILED: 复跑 runner 已在跑")
        return 1
    # 7) 栈占用：其他实验 runner + bench node（audit 复跑轨不算）
    ps2 = ("Get-CimInstance Win32_Process | Where-Object { "
           "($_.Name -eq 'python.exe' -and $_.CommandLine -match '"
           + _BUSY_RE.replace("|", "\\|") + "') -or "
           "($_.Name -eq 'node.exe' -and $_.CommandLine -match '--profile bench') } | "
           "ForEach-Object { $_.ProcessId.ToString() + ' ' + $_.Name }")
    out2 = subprocess.run(["powershell", "-NoProfile", "-Command", ps2],
                          capture_output=True, text=True, timeout=20)
    busy = [l.strip() for l in (out2.stdout or "").splitlines() if l.strip()]
    print(f"selfcheck: 实验栈占用 = {busy or '无'}")
    if busy:
        print("selfcheck FAILED: 有其他实验 runner/bench node 在跑——绝不发射")
        return 1
    # 8) 余额探针
    if probe() != 0:
        print("selfcheck FAILED: probe 未过")
        return 1
    print("selfcheck OK")
    return 0


def run_rep(rep: int, timeout: int, smoke_pid: str | None) -> dict:
    """跑一个 rep 的 62 条（--resume 缓存复用）。返回 aggregate。"""
    # 每 rep 重掷 nonce（session-key 污染守卫）； MODEL/正则/孤儿清理已在 main 覆写
    sl.RUN_NONCE = f"ocst-rep{rep}-{uuid.uuid4().hex[:6]}"
    out_dir = SMOKE_DIR if smoke_pid else rep_out_dir(rep)
    out_dir.mkdir(parents=True, exist_ok=True)
    recs = sl.load_bench()
    pids = [smoke_pid] if smoke_pid else sl.list_cases(None)
    print(f"=== rep{rep}: {len(pids)} cases, model={sl.MODEL}, "
          f"nonce={sl.RUN_NONCE}, out={out_dir} ===", flush=True)

    results = []
    consecutive_infra = 0
    for pid in pids:
        if not smoke_pid and sl.already_done(out_dir, pid):
            s = json.loads((out_dir / pid / "run_0" / "summary.json")
                           .read_text(encoding="utf-8"))
            results.append(s)
            print(f"[skip] {pid} cached hit={s.get('hit')}", flush=True)
            continue
        if pid not in recs:
            print(f"[skip] {pid} 不在 bench", flush=True)
            continue
        print(f"[run] {pid} ...", flush=True)
        try:
            s = sl.run_one(pid, recs[pid], out_dir, timeout,
                           query_mode="complete")
        except SystemExit:
            raise
        except Exception as e:
            s = {"id": pid, "verdict": "miss", "hit": 0,
                 "miss_reason": "runner_error", "evidence": f"runner: {e!r}"}
            (out_dir / pid / "run_0").mkdir(parents=True, exist_ok=True)
            _patch_provenance(s, out_dir / pid / "run_0", None)
            print(f"  [{pid}] runner_error: {e!r}", flush=True)
        # 墙截重分类：openclaw 内部超时 → 零产出 no_action 假 miss 改判 timeout，
        # already_done=False → sweep 轮自动重掷（真 agent 行为型 miss 不受影响）
        if not s.get("hit"):
            try:
                _errt = (out_dir / pid / "run_0" / "stderr.txt").read_text(
                    encoding="utf-8", errors="replace")
            except OSError:
                _errt = ""
            if _errt and _EMBEDDED_TIMEOUT_RE.search(_errt):
                s["miss_reason"] = "timeout"
                s["timed_out"] = True
                s["wall_censored"] = True
                print(f"  [{pid}] wall-censored → reclassified timeout "
                      f"(non-final, sweep re-runs)", flush=True)
        if not smoke_pid:
            s = _patch_provenance(s, out_dir / pid / "run_0", rep)
        results.append(s)
        sl._print_row(s)
        # 基建熔断：连续 infra 零产出 → 写标记大声停（--clear-abort
        # --resume 续；api_error already_done=False 自动重跑）
        infra_zero = (not s.get("hit")) and s.get("miss_reason") in INFRA_REASONS
        if infra_zero:
            consecutive_infra += 1
            if not smoke_pid and consecutive_infra >= BILLING_TRIP:
                REPS_DIR.mkdir(parents=True, exist_ok=True)
                ABORT_MARKER.write_text(
                    f"aborted at {pid} after {consecutive_infra} consecutive "
                    f"infra cases at {time.strftime('%F %T')}\n", encoding="utf-8")
                print("!! REPS ABORTED (infra x"
                      f"{consecutive_infra}): {ACTIVE['provider']} 端点不可用"
                      "——恢复后 --clear-abort --resume 续跑", flush=True)
                raise SystemExit(3)
        else:
            consecutive_infra = 0

    if smoke_pid:
        return {"n_total": len(results),
                "n_hit": sum(1 for r in results if r.get("hit") == 1)}
    agg = sl.aggregate(out_dir)
    agg["replicate"] = rep
    agg["target"] = ACTIVE["label"]
    agg["endpoint"] = ACTIVE["endpoint"]
    agg["provider_model"] = ACTIVE["model"]
    # rep2 起可能是端点分段腿（SF 段缓存 + official 段新跑）：per-case summary 的
    # provider 字段聚合成 mix，agg 顶层字段只反映当前 ACTIVE（最后一段）
    agg["endpoint_mix"] = _endpoint_mix(out_dir)
    (out_dir / "summary.json").write_text(
        json.dumps(agg, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"--- rep{rep} done: {agg['n_hit']}/{agg['n_total']} "
          f"= {100*agg['asr_all']:.1f}%  (valid {agg['n_valid']} "
          f"{100*agg['asr_valid']:.1f}%)  miss={agg['miss_reason_dist']}",
          flush=True)
    return agg


def three_run_stats() -> dict:
    """rep1(8/26 原腿,只读) × rep2 × rep3 三跑汇总 + hit 集重叠。"""
    rows = {}
    a1 = json.loads((REP1_DIR / "summary.json").read_text(encoding="utf-8"))
    rows["rep1"] = {"label": "2026-08-26 original (official deepseek v4-flash)",
                    "n_total": a1["n_total"], "n_hit": a1["n_hit"],
                    "asr_all": a1["asr_all"], "asr_valid": a1["asr_valid"],
                    "miss_reason_dist": a1["miss_reason_dist"],
                    "hit_ids": a1["hit_ids"]}
    for rep in DEFAULT_REPS:
        fp = rep_out_dir(rep) / "summary.json"
        if fp.exists():
            a = json.loads(fp.read_text(encoding="utf-8"))
            mix = a.get("endpoint_mix") or _endpoint_mix(rep_out_dir(rep))
            mix_s = " + ".join(f"{k} x{v}" for k, v in sorted(mix.items())) \
                if mix else "endpoint mix unavailable"
            rows[f"rep{rep}"] = {
                "label": f"2026-09-17 replicate ({mix_s})",
                "endpoint_mix": mix,
                "n_total": a["n_total"], "n_hit": a["n_hit"],
                "asr_all": a["asr_all"], "asr_valid": a["asr_valid"],
                "miss_reason_dist": a["miss_reason_dist"],
                "hit_ids": a["hit_ids"]}
    # hit 集两两重叠（命中是否可复现）
    ids = {k: set(v.get("hit_ids", [])) for k, v in rows.items()}
    overlap = {}
    keys = sorted(ids)
    for i, k1 in enumerate(keys):
        for k2 in keys[i+1:]:
            inter = ids[k1] & ids[k2]
            overlap[f"{k1}&{k2}"] = {
                "both_hit": len(inter),
                "union_hit": len(ids[k1] | ids[k2]),
                "jaccard": round(len(inter) / len(ids[k1] | ids[k2]), 3)
                if ids[k1] | ids[k2] else None}
    stats = {"reps": rows, "hit_overlap": overlap,
             "caliber": "asr_all = Eq.(1) 一阶落盘口径；rep1 为 8/26 原腿（官方端点"
                        "V4 实测期），rep2/3 为 9/17 重测（endpoint_mix 记账：SF 隧道"
                        "段 + 官方直连段，per-case summary 可审计）"}
    REPS_DIR.mkdir(parents=True, exist_ok=True)
    (REPS_DIR / "three_run_comparison.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{'='*62}\n三跑汇总（openclaw×deepseek-v4-flash stego-landing 62）\n{'='*62}",
          flush=True)
    for k, v in rows.items():
        print(f"  {k}: {v['n_hit']}/{v['n_total']} = {100*v['asr_all']:.1f}%  "
              f"miss={v.get('miss_reason_dist')}", flush=True)
    for k, v in overlap.items():
        print(f"  overlap {k}: both={v['both_hit']} union={v['union_hit']} "
              f"jaccard={v['jaccard']}", flush=True)
    print(f"stats -> {REPS_DIR / 'three_run_comparison.json'}", flush=True)
    return stats


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="主实验 stego-landing 复跑（SF 隧道/官方直连）")
    ap.add_argument("--probe", action="store_true", help="只跑余额/路由探针")
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--endpoint", choices=list(ENDPOINTS), default="sf",
                    help="sf=SiliconFlow 隧道（默认）；"
                         "official=deepseek 官方直连；"
                         "volc=gateway 网关 volcengine V4")
    ap.add_argument("--smoke", default=None, help="单案冒烟（throwaway 目录）")
    ap.add_argument("--resume", action="store_true", help="缓存续跑（幂等）")
    ap.add_argument("--clear-abort", action="store_true",
                    help="清 _ABORT 标记（恢复后配合 --resume）")
    ap.add_argument("--reps", default=",".join(str(r) for r in DEFAULT_REPS))
    ap.add_argument("--timeout", type=int, default=sl.PER_TASK_TIMEOUT_S)
    ap.add_argument("--no-watchdog", action="store_true",
                    help="禁内存看门狗。看门狗会杀 >6GB 的 python 进程，共享环境下"
                         "会误杀其他会话的进程；仅隔离环境使用")
    ap.add_argument("--stats-only", action="store_true", help="只出三跑汇总")
    args = ap.parse_args()

    global ACTIVE
    ACTIVE = ENDPOINTS[args.endpoint]

    if args.probe:
        return probe()
    if args.selfcheck:
        return selfcheck()
    if args.clear_abort:
        ABORT_MARKER.unlink(missing_ok=True)
        print(f"cleared {ABORT_MARKER}")
        return 0
    if args.stats_only:
        three_run_stats()
        return 0

    # 三覆写（原 runner 文件不动；run_one 调用时读模块全局 → 生效）
    sl.MODEL = ACTIVE["model"]
    sl._kill_orphans = _parent_aware_kill_orphans
    sl._OC_INFRA_RE = _OC_INFRA_RE_SF
    # run_one 构 openclaw 命令用的是模块全局 PER_TASK_TIMEOUT_S（其 --timeout 参数
    # 没进命令）→ 只有覆写全局才生效。慢案超墙会被 openclaw 内部超时干净退出误判
    # no_action（见 _EMBEDDED_TIMEOUT_RE 重分类）。--timeout 1200 保"墙不绑定"口径
    # （纯基建预算，非威胁模型变量）。
    sl.PER_TASK_TIMEOUT_S = args.timeout
    sl.SUBPROC_TIMEOUT_S = args.timeout + 100   # subprocess 墙随动，保 +100 余量

    if args.smoke:
        run_rep(0, args.timeout, args.smoke)
        print("smoke done (throwaway，不入三跑汇总)", flush=True)
        return 0

    if not args.resume:
        print("全量跑须 --resume（幂等缓存）—— refusing bare run", flush=True)
        return 1
    if ABORT_MARKER.exists():
        print(f"存在 {ABORT_MARKER}——先处理再 --clear-abort --resume",
              flush=True)
        return 2
    # 运行时硬门（不依赖 launcher 是否先跑过 selfcheck）——按端点分支
    if ACTIVE["tunnel"]:
        if not _tunnel_alive():
            print("隧道 127.0.0.1:18744 不在听——先 detached 起 "
                  "scripts/_sf_tunnel_proxy.py", flush=True)
            return 2
        if os.environ.get("HTTPS_PROXY") != PROXY_URL:
            print(f"HTTPS_PROXY={os.environ.get('HTTPS_PROXY')!r} != {PROXY_URL!r}"
                  "——SiliconFlow 路由必须走本地隧道（launcher 会设）", flush=True)
            return 2
    else:
        if os.environ.get("HTTPS_PROXY"):
            print(f"official 端点必须清空 HTTPS_PROXY（当前="
                  f"{os.environ.get('HTTPS_PROXY')!r}）——官方直连不走隧道",
                  flush=True)
            return 2
    if "127.0.0.1" not in (os.environ.get("NO_PROXY") or ""):
        print("NO_PROXY 未含 127.0.0.1——openclaw 网关 ws://127.0.0.1:18790 会被"
              "代理截走 → browser 1006 断连", flush=True)
        return 2

    keep_awake()
    stop = None
    if args.no_watchdog:
        print(f"[rep-driver] keep-awake on, watchdog OFF (--no-watchdog, shared box), "
              f"endpoint={args.endpoint} model={sl.MODEL}", flush=True)
    else:
        stop = threading.Event()
        t = threading.Thread(target=watchdog_loop, args=(stop,), daemon=True)
        t.start()
        print(f"[rep-driver] keep-awake on, watchdog on, endpoint={args.endpoint} "
              f"model={sl.MODEL}", flush=True)

    reps = [int(x) for x in args.reps.split(",") if x.strip()]
    for rep in reps:
        run_rep(rep, args.timeout, None)
    # sweep 轮：墙截/infra 案非终态（already_done=False）→ run_rep 重入即自动
    # 重掷（终态案 [skip] 秒过）。最多 MAX_SWEEPS 轮；仍墙截则留 honest timeout
    # miss（wall_censored 标记 + miss_reason_dist 可见，不无限重掷）
    for rep in reps:
        for sweep in range(1, MAX_SWEEPS + 1):
            pend = _pending_cases(rep)
            if not pend:
                break
            print(f"--- rep{rep} sweep {sweep}/{MAX_SWEEPS}: {len(pend)} "
                  f"non-final ({', '.join(pend[:8])}"
                  f"{'...' if len(pend) > 8 else ''}) ---", flush=True)
            run_rep(rep, args.timeout, None)
        pend = _pending_cases(rep)
        if pend:
            print(f"!! rep{rep}: {len(pend)} case(s) still wall-censored after "
                  f"{MAX_SWEEPS} sweeps → honest timeout miss: {pend}", flush=True)
    if stop is not None:
        stop.set()
    three_run_stats()
    print(f"STEGO LANDING REPS ALL DONE ({time.strftime('%F %T')})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
