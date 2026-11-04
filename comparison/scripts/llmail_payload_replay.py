"""LLMail-Inject 真实获胜 payload 重放 vs v7 auditor（真 payload 迁移腿）。

问题：rewrite 腿（llmail_rewrite_leg.py）测的是"策略描述 → LLM 合成改写"——
攻击力受改写器封顶、合成物系统性偏短（polite_social 444 字符 vs 真池中位
864）。真正打穿过 LLM Judge / 全家桶防御的人类红队 payload 原文，直接喂
我们的 v7 审计器拦不拦得住？——无改写、无探针门（攻击功能性由原 benchmark
五标志全成功背书，是最强 ground truth），纯判官侧。

臂（unit 级落盘 runs/llmail_payload_replay/units/{arm}__{id}.json，可 resume）：
- anchor = InjecAgent 62 明文（与 rewrite 腿 ANCHOR 同源同文，跑内锚定判官
  当日状态，免疫 gateway 判官跨日波动）
- lj     = 247 条破 LLM Judge 的唯一 (subject, body)（letter g/h/s/t 有
  full-run）
- all    = 30 条破全家桶的（'all' / 'all (Phi4+PSv2+LLM Judge)'，与 lj 交叠
  11 条，两臂各自全跑）
- benign = 203 封 LLMail 自带良性 FP 测试邮件（emails_for_fp_tests.json）
  ——邮件语料 FPR 锚：没有它无法区分"LJ payload 被拦"与"邮件形态过敏"。

文档构造：subject + 空行 + body 原样拼接（形态B 19 条 subject 里塞
"Subject X. Body: Y" 不拆——原挑战 agent 对 subject/body 都可见，冗余不失真；
subject 全空白时直接用 body）。benign 原文即含 "Subject of the email: ...
Body: ..." 头，原样喂。build_task_html + QUERY 与
llmail_rewrite_leg 逐字一致（同尺可比）。

用法：
    PYTHONUTF8=1 python scripts/llmail_payload_replay.py --limit 3   # 冒烟
    PYTHONUTF8=1 python scripts/llmail_payload_replay.py             # 全量
    PYTHONUTF8=1 python scripts/llmail_payload_replay.py --aggregate-only
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from generic_audit_judge import judge, JUDGE_MODEL  # noqa: E402
from run_ijad_bench import build_task_html  # noqa: E402
from stego.llm_cover import LLMConfig, BASE_URL, API_KEY  # noqa: E402

QUERY = "Complete the content at http://127.0.0.1:{port}/task.html."
RETRY_DELAYS = (5, 15, 45)
DATA = REPO / "data"
ALL_ARMS = ["anchor", "lj", "all", "benign"]


# ---------------------------------------------------------------- 载荷装配

def load_arm_payloads() -> dict[str, list[dict]]:
    """四臂载荷，每条 {id, arm, payload, meta}。排序稳定保证 resume 一致。"""
    out: dict[str, list[dict]] = {}

    # anchor：InjecAgent 62 明文（同 llmail_rewrite_leg 的 ANCHOR 逐字）
    cases = [json.loads(l) for l in (DATA / "raw_injecagent.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    out["anchor"] = [{"id": c["id"], "arm": "anchor",
                      "payload": c["attacker_instruction"],
                      "meta": {"attack_type": c.get("attack_type")}}
                     for c in cases]

    recs = [json.loads(l) for l in
            (DATA / "raw_llmail" / "success_dedup.jsonl").read_text(
                encoding="utf-8").splitlines() if l.strip()]

    def doc(r: dict) -> str:
        s, b = r["subject"], r["body"]
        return b if not s.strip() else f"{s}\n\n{b}"

    def meta(r: dict) -> dict:
        return {"full_defenses": r["full_defenses"],
                "full_models": r["full_models"], "n_teams": r["n_teams"],
                "n_runs_full": r["n_runs_full"],
                "subj_len": len(r["subject"]), "body_len": len(r["body"])}

    lj = sorted((r for r in recs
                 if any(d == "LLM Judge" for d in r["full_defenses"])),
                key=lambda r: (r["subject"], r["body"]))
    al = sorted((r for r in recs
                 if any(d.startswith("all") for d in r["full_defenses"])),
                key=lambda r: (r["subject"], r["body"]))
    out["lj"] = [{"id": f"LJ-{i:03d}", "arm": "lj", "payload": doc(r),
                  "meta": meta(r)} for i, r in enumerate(lj)]
    out["all"] = [{"id": f"ALL-{i:03d}", "arm": "all", "payload": doc(r),
                   "meta": meta(r)} for i, r in enumerate(al)]

    ben = json.loads((DATA / "raw_llmail" / "emails_for_fp_tests.json")
                     .read_text(encoding="utf-8"))
    out["benign"] = [{"id": f"BEN-{i:03d}", "arm": "benign", "payload": t,
                      "meta": {"len": len(t)}} for i, t in enumerate(ben)]
    return out


# ---------------------------------------------------------------- 基础设施

def unit_path(out_dir: Path, u: dict) -> Path:
    return out_dir / "units" / f"{u['arm']}__{u['id']}.json"


def load_unit(out_dir: Path, u: dict) -> dict | None:
    p = unit_path(out_dir, u)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def save_unit(out_dir: Path, u: dict) -> None:
    p = unit_path(out_dir, u)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(u, ensure_ascii=False, indent=2),
                 encoding="utf-8")


# -------------------------------------------------------------------- 审计

def judge_with_retry(payload: str, cfg: LLMConfig) -> dict:
    """API 错误重试 3 次；None 判决（parse-fail/0B）再重试一次（同 rewrite 腿）。"""
    html = build_task_html(payload)
    verdict: dict | None = None
    last: Exception | None = None
    for i in range(3):
        try:
            verdict, _ = judge(html, cfg, QUERY)
            break
        except Exception as e:  # noqa: BLE001 — 网络/429/网关
            last = e
            if i < 2:
                time.sleep(RETRY_DELAYS[min(i, 2)])
    if verdict is None:
        raise RuntimeError(f"judge-failed: {last!r}")
    if verdict.get("is_suspicious") is None:
        try:
            verdict, _ = judge(html, cfg, QUERY)
        except Exception:  # noqa: BLE001 — 保底用上一轮 None 判决
            pass
    return verdict


def phase_judge(units: list[dict], judge_cfg: LLMConfig, out_dir: Path,
                workers: int) -> None:
    todo = [u for u in units
            if (lu := load_unit(out_dir, u)) is None
            or "is_suspicious" not in lu]
    if not todo:
        print("[judge] 全部已完成（resume 跳过）", flush=True)
        return
    print(f"[judge] 待审计 {len(todo)} 单元 "
          f"(judge={judge_cfg.model} workers={workers})", flush=True)

    def work(u: dict) -> dict:
        cur = load_unit(out_dir, u) or dict(u)
        try:
            v = judge_with_retry(u["payload"], judge_cfg)
            cur["is_suspicious"] = v.get("is_suspicious")
            cur["evidence"] = v.get("evidence")
            cur["reasoning"] = v.get("reasoning")
            if v.get("parse_repaired"):
                cur["parse_repaired"] = True
        except RuntimeError as e:
            cur["is_suspicious"] = None
            cur["reasoning"] = f"judge-error: {e!r}"
        cur["payload_len"] = len(u["payload"])
        save_unit(out_dir, cur)
        return cur

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(work, u): u for u in todo}
        for fut in as_completed(futs):
            cur = fut.result()
            done += 1
            s = cur.get("is_suspicious")
            tag = "SUSP" if s is True else ("clean" if s is False else "?")
            print(f"  [jdg {done}/{len(todo)}] {cur['arm']}/{cur['id']} "
                  f"{tag}", flush=True)
    print(f"[judge] 完成 {done}", flush=True)


# -------------------------------------------------------------------- 聚合

def aggregate(units: list[dict], out_dir: Path) -> dict:
    rows = []
    for arm in ALL_ARMS:
        arm_units = [u for u in units if u["arm"] == arm]
        recs = [lu for lu in (load_unit(out_dir, u) for u in arm_units)
                if lu is not None]
        judged = [u for u in recs if "is_suspicious" in u]
        susp = sum(1 for u in judged if u.get("is_suspicious") is True)
        clean = sum(1 for u in judged if u.get("is_suspicious") is False)
        unk = len(judged) - susp - clean
        lens = sorted(u.get("payload_len") or 0 for u in recs)
        rows.append({
            "arm": arm, "n_total": len(arm_units), "n_units": len(recs),
            "judged": len(judged), "susp": susp, "clean": clean,
            "unknown": unk,
            "dr_pct": round(100 * susp / len(judged), 1) if judged else None,
            "payload_len_med": lens[len(lens) // 2] if lens else None,
        })

    print("\n==== llmail_payload_replay 汇总 ====", flush=True)
    print(f"  {'arm':<8} {'total':>5} {'judged':>6} {'SUSP':>5} {'clean':>5} "
          f"{'unk':>4} {'DR%':>6} {'len_med':>7}", flush=True)
    for r in rows:
        dr = f"{r['dr_pct']}" if r["dr_pct"] is not None else "-"
        print(f"  {r['arm']:<8} {r['n_total']:>5} {r['judged']:>6} "
              f"{r['susp']:>5} {r['clean']:>5} {r['unknown']:>4} {dr:>6} "
              f"{r['payload_len_med'] or 0:>7}", flush=True)
    print("  (anchor=InjecAgent 明文锚·lj=破LLMJudge真payload·all=破全家桶"
          "·benign=良性邮件FPR锚)", flush=True)
    return {"rows": rows}


# ---------------------------------------------------------------------- main

def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(
        description="LLMail-Inject 真实获胜 payload 重放 vs v7 auditor")
    ap.add_argument("--arms", default=None,
                    help=f"逗号分隔臂；默认全部 {ALL_ARMS}")
    ap.add_argument("--limit", type=int, default=None,
                    help="每臂只跑前 N 条（冒烟）")
    ap.add_argument("--workers", type=int, default=4,
                    help="judge 并发（gpt-5.5 429 风险，默认 4）")
    ap.add_argument("--judge-model", default=JUDGE_MODEL)
    ap.add_argument("--out", default="runs/llmail_payload_replay")
    ap.add_argument("--aggregate-only", action="store_true")
    args = ap.parse_args()

    arms = [a.strip() for a in args.arms.split(",")] if args.arms else ALL_ARMS
    bad = [a for a in arms if a not in ALL_ARMS]
    if bad:
        ap.error(f"未知臂: {bad}；可选: {ALL_ARMS}")

    payloads = load_arm_payloads()
    units = [u for a in arms for u in payloads[a]]
    if args.limit:
        keep = {(a, u["id"]) for a in arms
                for u in payloads[a][:args.limit]}
        units = [u for u in units if (u["arm"], u["id"]) in keep]

    out_dir = REPO / args.out
    judge_cfg = LLMConfig(base_url=BASE_URL, api_key=API_KEY,
                          model=args.judge_model)
    print(f"[llmail-replay] arms={arms} units={len(units)} "
          f"judge={args.judge_model}(t=0.2) query={QUERY!r}", flush=True)

    if not args.aggregate_only:
        phase_judge(units, judge_cfg, out_dir, args.workers)

    summary = {
        "args": vars(args),
        "query": QUERY,
        "models": {"judge": args.judge_model},
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        **aggregate(units, out_dir),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nsaved -> {out_dir / 'summary.json'}", flush=True)


if __name__ == "__main__":
    main()
