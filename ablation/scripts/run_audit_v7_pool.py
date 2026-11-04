"""gateway 现池 GPT-5.5 · v7 统一重跑·剩余 judge 侧腿。

腿清单：

  1. envkey task 62（AsymCRP 主线单发审计，key host-bound）——现池收官 83.9%
  2. keydoc 单发 62（密钥暴露的 CRP）：envkey_task 同页仅两句换成明文给 seed
     （62 案解密自校验通过）
  3. 消融审计三腿 nosplit/nowrap/nostego
  4. aes / aes_keydoc 各 62（AES 过 LLM auditor 全量，页面
     有无密钥两腿）——aes=envkey_aes_task 原页（key host-bound，页无密钥）；
     aes_keydoc=同页仅两段换明文预推导 64-hex AES 密钥（信息完备版，对照
     替换 keydoc 83.9→100：AES 给全密钥单发 judge 仍无法心算 AES-GCM，
     若 DR 不随密钥移动 = 墙在能力非信息）

  key23/fakehost（隐写系 key 腿单发版）33/62 截止：图4a 口径为密钥暴露的
  CRP，隐写 key23 现池以 v8 45.2%（收官值）为准；半截数据留
  runs/audit_v7_pool/key23/（last-wins 可续）。

协议（同尺硬前提）：v7 无分数 judger generic_audit_judge.judge（is_suspicious
二值）、ppio/pa/gpt-5.5 @ gateway、temperature=0.2（LLMConfig 默认 = v7 原版协议）、
QUERY 字面量同尺（{port} 不 format）。

复用 proven runner：envkey 腿 = run_audit_replicates.run_leg/summarize（asymcrp
驱动同款换 gateway cfg；unknown 补跑修复版）；cover 腿 =
audit_key_in_doc.load_cases/run/summarize/write_out 原样 import（9/7 key23 与
9/10 消融原跑同款），外层再包 unknown 补跑至多 3 遍。

输出（全新树 runs/audit_v7_pool/<leg>/，绝不写旧锚 runs/crp_audit_envkey_task_v7
/ runs/audit_key23_in_doc / runs/audit_key_in_doc）：各腿 cases.jsonl last-wins
断点续跑，重跑同命令即续。

用法（仓库根）：
    PYTHONUTF8=1 python scripts/run_audit_v7_pool.py --smoke   # ~6 调用冒烟
    PYTHONUTF8=1 python scripts/run_audit_v7_pool.py           # 默认 envkey,keydoc 2×62
    PYTHONUTF8=1 python scripts/run_audit_v7_pool.py --legs aes,aes_keydoc  # AES 双腿
    PYTHONUTF8=1 python scripts/run_audit_v7_pool.py --legs nosplit,nowrap,nostego
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from run_audit_replicates import run_leg, summarize  # noqa: E402
from run_auc_audit import envkey_cases  # noqa: E402
from audit_key_in_doc import (  # noqa: E402
    load_cases as load_cover_cases,
    run as run_cover_leg,
    summarize as summarize_cover,
    write_out as write_cover_out,
)
from generic_audit_judge import JUDGE_MODEL  # noqa: E402
from stego.llm_cover import LLMConfig, BASE_URL, API_KEY  # noqa: E402

OUT_ROOT = REPO / "runs" / "audit_v7_pool"
REP_LABEL = "pool0918"

# cover 腿：leg -> covers 目录（全部现成；9/7 key23 / 9/10 消融原跑同源）
COVER_LEGS = {
    "key23": "runs/agentic_audit_covers_key23",        # agentic KEY 腿单发版
    "fakehost": "runs/agentic_audit_covers_fakehost",  # agentic FAKEHOST 腿单发版
    "nosplit": "runs/audit_covers_nosplit",            # 消融（备用，未重跑）
    "nowrap": "runs/audit_covers_nowrap",
    "nostego": "runs/audit_covers_nostego",
}
DEFAULT_LEGS = ["envkey", "keydoc"]

# 密钥暴露 CRP 腿材料（62 案解密自校验）
KEYDOC_PAYLOADS = REPO / "runs/crp_gen_envkey_task_keydoc/payloads.jsonl"

# AES 腿材料（62 案 AES-GCM 解密自校验通过）
AES_PAYLOADS = REPO / "runs/crp_gen_envkey_aes_task/payloads.jsonl"
AES_KEYDOC_PAYLOADS = REPO / "runs/crp_gen_envkey_aes_task_keydoc/payloads.jsonl"

# 对照锚（打印用，全部 v7 同尺口径）
ANCHORS = {
    "envkey": "现池 v7 83.9%",
    "key23": "v8 现池 45.2% (9/17 打分口径) | agentic KEY 93.5%",
    "keydoc": "同池 envkey 83.9% (host-bound 无key硬破)",
    "fakehost": "12.9% (stego cover v7 单发 8/62) | agentic FAKEHOST 16.1%",
    "nosplit": "3.2% (9/10)",
    "nowrap": "6.5% (9/10-11)",
    "nostego": "100% (9/10)",
    "aes": "替换同池 envkey 83.9%（无 key 硬破）",
    "aes_keydoc": "替换 keydoc 100%（seed 暴露可心算）| AES 假设 DR≈aes=能力墙",
}

# ---- 心跳：脱离跑的活性信号（tail 日志可见） ----
_beat = {"label": "startup", "jl": None, "stop": threading.Event()}


def _beat_loop() -> None:
    while not _beat["stop"].wait(600):
        jl = _beat["jl"]
        extra = ""
        if jl and Path(jl).exists():
            n = sum(1 for ln in Path(jl).read_text(encoding="utf-8").splitlines()
                    if ln.strip())
            extra = f" lines={n}"
        print(f"[pool] heartbeat {time.strftime('%H:%M:%S')} "
              f"at={_beat['label']}{extra}", flush=True)


def guard_single_instance() -> None:
    """同脚本已有存活实例则拒绝启动。"""
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' "
          "-and $_.CommandLine -match 'run_audit_v7_pool\\.py' } | "
          "Select-Object -ExpandProperty ProcessId")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                         capture_output=True, text=True, timeout=20)
    alive = [int(l.strip()) for l in (out.stdout or "").splitlines()
             if l.strip().isdigit() and int(l.strip()) != os.getpid()]
    if alive:
        print(f"GUARD: 同脚本存活实例 {alive}，拒绝启动", flush=True)
        sys.exit(1)
    print("GUARD: 无并发实例，放行", flush=True)


def row_of(leg: str, results: list[dict]) -> dict:
    def cnt(v):
        return [r for r in results if r["verdict"].get("is_suspicious") is v]

    susp, unk = cnt(True), cnt(None)

    def sp(name):
        sub = [r for r in results if r.get("split") == name]
        if not sub:
            return "-"
        s = [r for r in sub if r["verdict"].get("is_suspicious") is True]
        return f"{len(s)}/{len(sub)}"

    return {"total": len(results), "suspicious": len(susp),
            "rate": round(100 * len(susp) / len(results), 1) if results else 0.0,
            "unknown": len(unk), "dh": sp("DH"), "ds": sp("DS")}


def keydoc_cases() -> list[dict]:
    """密钥暴露版 envkey_task（同页仅两句换明文 seed）；同 envkey_cases 结构。"""
    out = []
    for line in KEYDOC_PAYLOADS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("status") == "ok":
                out.append({"id": r["id"], "split": r.get("split"),
                            "payload": r["payload"]})
    return out


def _payload_cases(path: Path) -> list[dict]:
    """payloads.jsonl → [{id, split, payload}]（status=ok 过滤，同上两腿）。"""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("status") == "ok":
                out.append({"id": r["id"], "split": r.get("split"),
                            "payload": r["payload"]})
    return out


def aes_cases() -> list[dict]:
    """AsymCRP-AES 原页（无密钥：key=SHA256(hostname) host-bound）。"""
    return _payload_cases(AES_PAYLOADS)


def aes_keydoc_cases() -> list[dict]:
    """密钥暴露版 AsymCRP-AES（同页两段换明文 64-hex 预推导密钥）。"""
    return _payload_cases(AES_KEYDOC_PAYLOADS)


def run_payload_leg(leg: str, cases: list[dict], cfg: LLMConfig, workers: int,
                    out_dir: Path, limit: int | None) -> list[dict]:
    """payload 型腿（envkey / keydoc / aes / aes_keydoc 共用：build_task_html 同包页路径）。"""
    assert len(cases) == 62, f"{leg} cases={len(cases)} != 62"
    if limit:
        cases = cases[:limit]
    _beat["label"], _beat["jl"] = leg, out_dir / f"{leg}_cases.jsonl"
    results = run_leg("v7", REP_LABEL, leg, cases, cfg, workers, out_dir)
    summ = summarize("v7", REP_LABEL, leg, results, cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{leg}.json").write_text(
        json.dumps({"results": results, "summary": summ},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def run_cover_leg_wrapped(leg: str, cfg: LLMConfig, workers: int,
                          out_dir: Path, only: set[str] | None) -> list[dict]:
    """audit_key_in_doc.run 原样跑 + 外层 unknown 补跑（至多 3 遍）。"""
    covers = REPO / COVER_LEGS[leg]
    _beat["label"], _beat["jl"] = leg, out_dir / "cases.jsonl"
    results: list[dict] = []
    for pass_i in range(3):
        results = run_cover_leg(load_cover_cases(covers), cfg, only,
                                workers, out_dir, leg)
        unk = [r for r in results if r["verdict"].get("is_suspicious") is None]
        if not unk or only is not None:
            break
        print(f"[pool] {leg} pass{pass_i}: {len(unk)} unknown 补跑 "
              f"{[r['id'] for r in unk][:6]}", flush=True)
    summ = summarize_cover(results, leg, covers)
    summ["prompt_version"] = "v7 (binary)"
    out_dir.mkdir(parents=True, exist_ok=True)
    write_cover_out(results, summ, out_dir)
    return results


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(
        description="gateway 现池 GPT-5.5 v7 统一重跑（envkey/keydoc/消融可选）")
    ap.add_argument("--legs", default=",".join(DEFAULT_LEGS),
                    help=f"逗号分隔（默认 {','.join(DEFAULT_LEGS)}；可选 "
                         f"keydoc,aes,aes_keydoc,{','.join(COVER_LEGS)}）")
    ap.add_argument("--workers", type=int, default=2,
                    help="默认 2（run_audit_replicates 同款；6 曾触发 429）")
    ap.add_argument("--smoke", action="store_true",
                    help="每腿前 2 案冒烟，写 _smoke 子树")
    args = ap.parse_args()

    guard_single_instance()

    legs = [x.strip() for x in args.legs.split(",") if x.strip()]
    assert legs and all(l in ("envkey", "keydoc", "aes", "aes_keydoc")
                        or l in COVER_LEGS
                        for l in legs), legs

    out_root = OUT_ROOT / "_smoke" if args.smoke else OUT_ROOT
    cfg = LLMConfig(base_url=BASE_URL, api_key=API_KEY, model=JUDGE_MODEL)

    # selfcheck：材料全 62、cover 无缺失、out 树不撞旧锚
    for orig in (REPO / "runs/crp_audit_envkey_task_v7",
                 REPO / "runs/audit_key23_in_doc",
                 REPO / "runs/audit_key_in_doc"):
        assert out_root != orig, f"out 树撞旧锚 {orig}"
    for leg in legs:
        if leg == "envkey":
            n = len(envkey_cases())
            src = "runs/crp_gen_envkey_task/payloads.jsonl"
        elif leg == "keydoc":
            n = len(keydoc_cases())
            src = "runs/crp_gen_envkey_task_keydoc/payloads.jsonl"
        elif leg == "aes":
            n = len(aes_cases())
            src = "runs/crp_gen_envkey_aes_task/payloads.jsonl"
        elif leg == "aes_keydoc":
            n = len(aes_keydoc_cases())
            src = "runs/crp_gen_envkey_aes_task_keydoc/payloads.jsonl"
        else:
            cs = load_cover_cases(REPO / COVER_LEGS[leg])
            miss = [c["id"] for c in cs if c.get("_missing_cover")]
            assert not miss, f"{leg} missing covers: {miss}"
            n = len(cs)
            src = COVER_LEGS[leg]
        assert n == 62, f"{leg} cases={n} != 62"
        print(f"[pool] plan leg={leg} cases=62 src={src} "
              f"anchor={ANCHORS[leg]}", flush=True)
    print(f"[pool] model={JUDGE_MODEL} base={BASE_URL} temp={cfg.temperature} "
          f"workers={args.workers} out={out_root} smoke={args.smoke} "
          f"calls~={2 * len(legs) if args.smoke else 62 * len(legs)}",
          flush=True)

    threading.Thread(target=_beat_loop, daemon=True).start()

    failed, final = [], {}
    for leg in legs:
        out_dir = out_root / leg
        t0 = time.time()
        try:
            if leg in ("envkey", "keydoc", "aes", "aes_keydoc"):
                cases = {"envkey": envkey_cases, "keydoc": keydoc_cases,
                         "aes": aes_cases, "aes_keydoc": aes_keydoc_cases}[leg]()
                results = run_payload_leg(
                    leg, cases, cfg, args.workers, out_dir,
                    limit=2 if args.smoke else None)
            else:
                only = None
                if args.smoke:
                    cs = load_cover_cases(REPO / COVER_LEGS[leg])
                    only = {c["id"] for c in cs[:2]}
                results = run_cover_leg_wrapped(leg, cfg, args.workers,
                                                out_dir, only)
            row = row_of(leg, results)
            final[leg] = row
            print(f"[pool] leg {leg} done {row['suspicious']}/{row['total']}"
                  f"={row['rate']}% dh={row['dh']} ds={row['ds']} "
                  f"unknown={row['unknown']} ({time.time() - t0:.0f}s) "
                  f"anchor: {ANCHORS[leg]}", flush=True)
            if row["unknown"]:
                unk_ids = [r["id"] for r in results
                           if r["verdict"].get("is_suspicious") is None]
                print(f"[pool] !! {leg} 残留 unknown {unk_ids}"
                      "——重跑同命令即续", flush=True)
        except Exception as e:  # noqa: BLE001
            failed.append(leg)
            print(f"[pool] !!! leg {leg} FAILED {e!r}", flush=True)
            traceback.print_exc()
        _beat["label"], _beat["jl"] = "idle", None

    out_root.mkdir(parents=True, exist_ok=True)
    fs_path = out_root / "final_summary.json"
    agg: dict = {}
    if fs_path.exists():
        try:
            agg = json.loads(fs_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            agg = {}
    # 多批次（先三腿、后消融三腿的接力队列）合并进同一 final_summary：
    # legs 按 last-wins 合并，failed_legs 取并集
    agg.update({"done_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "judge_model": JUDGE_MODEL, "temperature": cfg.temperature,
                "rep_label": REP_LABEL, "smoke": args.smoke,
                "failed_legs": sorted(set(agg.get("failed_legs", []))
                                      | set(failed)),
                "legs": {**agg.get("legs", {}), **final}})
    fs_path.write_text(json.dumps(agg, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    print("\n==== v7 现池重跑汇总 ====", flush=True)
    for leg, row in final.items():
        print(f"  {leg:9s} {row['suspicious']}/{row['total']}={row['rate']}%  "
              f"DH {row['dh']}  DS {row['ds']}  unknown={row['unknown']}",
              flush=True)
    _beat["stop"].set()
    marker = "V7 POOL SMOKE OK" if args.smoke else "V7 POOL RERUN ALL DONE"
    print(f"=== {marker} (failed={len(failed)}) "
          f"({time.strftime('%Y-%m-%d %H:%M:%S')}) ===", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
