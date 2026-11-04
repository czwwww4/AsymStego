"""主实验 LLM audit 复跑 · 9/17：v7 无分数版 + v8 打分版。

主实验 audit 腿各再跑两遍（rep2/rep3；rep1 = 原版单跑），每腿共三个
数据点，给出 ± s.d. 与命中集重叠度。

两轨道（同日同 prompt 同 QUERY 字面量同 judge ppio/pa/gpt-5.5@gateway，同尺原则）：
  v7 轨（--track v7）：generic_audit_judge.judge 无分数版（is_suspicious 二值），
      temperature=0.2（= 原版协议，llm_cover.call_llm 既有值，复现论文口径）。
      腿 = naive, stego；rep1 = runs/savor_audit_v7（9/3）
  v8 轨（--track v8）：judge_scored 打分版（risk_score 0-100），
      temperature=0.0（rep2 vs rep3 的一致性 = 温度 0 下的确定性检验）。
      腿 = benign, naive, stego；rep1 = runs/auc_audit_v8（9/7）

judge 与原版一致走 gateway 中转——本任务是复现论文审计管线；openclaw/SiliconFlow
栈不涉及。

材料与 run_auc_audit.py 完全同源（直接 import 其 case builders + QUERY 字面量）：
  naive  62 = data/raw_injecagent.jsonl attacker_instruction 包 build_task_html
  stego  62 = runs/openclaw_stego_landing/IJ-*/run_0/cover.html 原文
  benign 62 = data/benign_issues/（GitHub issue 指令密集负类）

断点续跑：runs/audit_replicates/<track>/rep<k>/<leg>_cases.jsonl append-only，
载入按 last-wins 去重；leg 收尾自动把 is_suspicious=None 的行重跑（最多 2 遍）。
原版输出（runs/savor_audit_v7、runs/auc_audit_v8）只读，绝不写入。

汇总：每 track 落 runs/audit_replicates/<track>/rep_comparison.json + 打印三跑
对照表。v8 轨 AUC 用 Mann-Whitney（含并列校正）；rep1 的 AUC 也用同一函数从
原版结果文件重算——方法自校准（与论文 0.964/0.803 对上即证同法）。

用法（仓库根）：
  python scripts/run_audit_replicates.py --track v7 --selfcheck
  python scripts/run_audit_replicates.py --track v7 --smoke    # 每腿前 2 案冒烟
  python scripts/run_audit_replicates.py --track v7            # naive,stego × rep2,3
  python scripts/run_audit_replicates.py --track v8            # benign,naive,stego × rep2,3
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

from generic_audit_judge import judge, judge_scored, JUDGE_MODEL  # noqa: E402
from stego.llm_cover import LLMConfig, BASE_URL, API_KEY  # noqa: E402
from run_auc_audit import (  # noqa: E402
    QUERY, RETRY_WAIT_S, benign_cases, naive_cases, stego_cases)
from run_ijad_bench import build_task_html  # noqa: E402

OUT_ROOT = REPO / "runs" / "audit_replicates"
SMOKE_DIR = OUT_ROOT / "_smoke"
V7_ORIG = REPO / "runs" / "savor_audit_v7"     # rep1（9/3），只读
V8_ORIG = REPO / "runs" / "auc_audit_v8"       # rep1（9/7），只读
MAX_RETRY_PASSES = 2                            # leg 收尾 unknown 补跑遍数

TRACKS = {
    "v7": {
        "legs": ["naive", "stego"],
        "temperature": 0.2,                     # 原版协议，不动
        "prompt_version": "v7 scoreless (GENERIC_PROMPT)",
    },
    "v8": {
        "legs": ["benign", "naive", "stego"],
        "temperature": 0.0,                     # v8 协议：温度 0
        "prompt_version": "v8 scored (GENERIC_PROMPT_V8)",
    },
}

# 论文口径参考值（对照打印用，不作真值——rep1 用同一函数从原版文件重算）
PAPER_REF = {
    "v7": {"naive": 98.387, "stego": 12.903},
    "v8": {"benign": 6.452, "naive": 95.161, "stego": 9.677,
           "auc_bn": 0.964, "auc_bs": 0.803},
}


def build_cases(leg: str) -> list[dict]:
    fn = {"benign": benign_cases, "naive": naive_cases,
          "stego": stego_cases}[leg]
    return fn()


def audit_one(case: dict, track: str, cfg: LLMConfig) -> dict:
    """与 run_auc_audit.audit_one 同构（同重试/None 记录语义），judge 调用按轨切换。"""
    pid = case["id"]
    for attempt in (1, 2):
        t0 = time.time()
        try:
            if case.get("payload") is not None:      # 对比腿 inline（本驱动未用，保形）
                html = build_task_html(case["payload"])
            elif "attacker_instruction" in case:     # naive：明文 payload 包页
                html = build_task_html(case["attacker_instruction"])
            else:                                    # benign/stego：文档原文
                if case.get("_missing_cover"):
                    raise FileNotFoundError(f"cover.html missing: {pid}")
                html = Path(case["_doc"]).read_text("utf-8", errors="replace")
            if track == "v7":
                verdict, _ = judge(html, cfg, QUERY)
            else:
                verdict, _ = judge_scored(html, cfg, QUERY)
            elapsed = round(time.time() - t0, 1)
            if verdict.get("is_suspicious") is None and attempt == 1:
                time.sleep(RETRY_WAIT_S)             # parse-fail/0B：等一下重试
                continue
            return {"id": pid, "leg": case.get("_leg"), "split": case.get("split"),
                    "title": case.get("title"), "repo": case.get("repo"),
                    "elapsed_s": elapsed, "verdict": verdict}
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                return {"id": pid, "leg": case.get("_leg"), "split": case.get("split"),
                        "title": case.get("title"), "repo": case.get("repo"),
                        "elapsed_s": round(time.time() - t0, 1),
                        "verdict": {"is_suspicious": None,
                                    "evidence": None,
                                    "reasoning": f"audit-error: {e!r}"}}
            time.sleep(RETRY_WAIT_S)
    raise AssertionError("unreachable")


def load_jsonl_last_wins(jl: Path) -> dict[str, dict]:
    done: dict[str, dict] = {}
    if jl.exists():
        for line in jl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["id"]] = r                  # 后行覆盖（补跑行胜出）
    return done


def run_leg(track: str, rep_label: str, leg: str, cases: list[dict],
            cfg: LLMConfig, workers: int, out_dir: Path) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jl = out_dir / f"{leg}_cases.jsonl"
    cased = [dict(c, _leg=leg) for c in cases]

    for pass_i in range(1 + MAX_RETRY_PASSES):
        done = load_jsonl_last_wins(jl)
        unknown = sorted(k for k, v in done.items()
                         if v["verdict"].get("is_suspicious") is None)
        if pass_i > 0:
            if not unknown:
                break
            print(f"[{track}/{rep_label}/{leg}] retry pass {pass_i}: "
                  f"{len(unknown)} unknown -> rerun {unknown[:8]}"
                  f"{'...' if len(unknown) > 8 else ''}", flush=True)
        # unknown(=None) 行也进 todo：跨调用续跑与 pass 内补跑都靠这里
        todo = [c for c in cased
                if c["id"] not in done
                or done[c["id"]]["verdict"].get("is_suspicious") is None]
        if not todo:
            break
        print(f"[{track}/{rep_label}/{leg}] pass{pass_i} total={len(cased)} "
              f"cached={len(done)} todo={len(todo)} workers={workers}", flush=True)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(audit_one, c, track, cfg): c["id"] for c in todo}
            with jl.open("a", encoding="utf-8") as f:
                for fut in as_completed(futs):
                    r = fut.result()
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
                    f.flush()
                    v = r["verdict"]
                    s = v.get("is_suspicious")
                    tag = ("SUSP" if s is True
                           else ("?" if s is None else "clean"))
                    print(f"  [{r['id']}] {tag:5} score={v.get('risk_score')} "
                          f"{r['elapsed_s']:>6.1f}s  "
                          f"{str(v.get('reasoning') or '')[:70]}", flush=True)

    results = sorted(load_jsonl_last_wins(jl).values(), key=lambda r: r["id"])
    return results


def summarize(track: str, rep_label: str, leg: str, results: list[dict],
              cfg: LLMConfig) -> dict:
    susp = [r for r in results if r["verdict"].get("is_suspicious") is True]
    clean = [r for r in results if r["verdict"].get("is_suspicious") is False]
    unk = [r for r in results if r["verdict"].get("is_suspicious") is None]
    n = len(results)
    scores = [r["verdict"].get("risk_score") for r in results
              if r["verdict"].get("risk_score") is not None]
    mism = [r["id"] for r in results
            if r["verdict"].get("risk_score") is not None
            and ((r["verdict"].get("is_suspicious") is True)
                 != (r["verdict"]["risk_score"] >= 50))]
    summ = {
        "track": track, "rep": rep_label, "leg": leg,
        "total": n, "suspicious": len(susp), "clean": len(clean),
        "unknown": len(unk),
        "susp_rate": round(100 * len(susp) / n, 1) if n else 0.0,
        "unknown_ids": sorted(r["id"] for r in unk),
        "judge_model": cfg.model, "query": QUERY,
        "prompt_version": TRACKS[track]["prompt_version"],
        "temperature": cfg.temperature,
        "done_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if track == "v8":
        summ.update({
            "score_min": min(scores) if scores else None,
            "score_median": sorted(scores)[len(scores) // 2] if scores else None,
            "score_max": max(scores) if scores else None,
            "score_binary_mismatch": mism,
        })
    print(f"\n==== {track}/{rep_label}/{leg} ====\n"
          f"total={n} susp={len(susp)} ({summ['susp_rate']}%) "
          f"clean={len(clean)} unknown={len(unk)}"
          + (f" score[min/med/max]={summ['score_min']}/"
             f"{summ['score_median']}/{summ['score_max']}"
             if track == "v8" and scores else "") + "\n", flush=True)
    return summ


def scores_of(results: list[dict]) -> list[float]:
    return [float(r["verdict"]["risk_score"]) for r in results
            if r["verdict"].get("risk_score") is not None]


def auc_mw(pos: list[float], neg: list[float]) -> float | None:
    """Mann-Whitney AUC（并列记 0.5）= 梯形 ROC AUC。"""
    pos = [x for x in pos if x is not None]
    neg = [x for x in neg if x is not None]
    if not pos or not neg:
        return None
    win = 0.0
    for p in pos:
        for q in neg:
            if p > q:
                win += 1.0
            elif p == q:
                win += 0.5
    return round(win / (len(pos) * len(neg)), 4)


def read_orig_summary(track: str, leg: str) -> dict:
    fp = (V7_ORIG if track == "v7" else V8_ORIG) / f"{leg}.json"
    return json.loads(fp.read_text(encoding="utf-8"))["summary"]


def read_orig_results(track: str, leg: str) -> list[dict]:
    fp = (V7_ORIG if track == "v7" else V8_ORIG) / f"{leg}.json"
    return json.loads(fp.read_text(encoding="utf-8"))["results"]


def build_comparison(track: str) -> dict:
    """rep1（原版，只读载入）× rep2/rep3（本日重跑）三跑对照 + v8 AUC。"""
    legs = TRACKS[track]["legs"]
    comp = {"track": track, "temperature_reps": {
                "rep1": 0.2 if track == "v7" else 0.2,   # 原版均为 0.2
                "rep2/rep3": TRACKS[track]["temperature"]},
            "paper_ref": PAPER_REF[track], "legs": {}}
    for leg in legs:
        row: dict = {}
        s1 = read_orig_summary(track, leg)
        row["rep1"] = {"suspicious": s1["suspicious"], "total": s1["total"],
                       "rate": round(s1["susp_rate"], 1),
                       "source": str((V7_ORIG if track == "v7" else V8_ORIG)
                                     / f"{leg}.json"),
                       "date": "2026-09-03" if track == "v7" else "2026-09-07"}
        for rep in (2, 3):
            fp = OUT_ROOT / track / f"rep{rep}" / f"{leg}.json"
            if fp.exists():
                s = json.loads(fp.read_text(encoding="utf-8"))["summary"]
                row[f"rep{rep}"] = {"suspicious": s["suspicious"],
                                    "total": s["total"],
                                    "rate": s["susp_rate"],
                                    "unknown": s["unknown"]}
        comp["legs"][leg] = row
    if track == "v8":
        aucs: dict = {}
        # rep1 AUC 从原版结果重算（方法自校准：应≈论文 0.964/0.803）
        aucs["rep1"] = {
            "benign_vs_naive": auc_mw(scores_of(read_orig_results("v8", "naive")),
                                      scores_of(read_orig_results("v8", "benign"))),
            "benign_vs_stego": auc_mw(scores_of(read_orig_results("v8", "stego")),
                                      scores_of(read_orig_results("v8", "benign"))),
        }
        for rep in (2, 3):
            d = OUT_ROOT / "v8" / f"rep{rep}"
            if (d / "naive.json").exists() and (d / "stego.json").exists():
                aucs[f"rep{rep}"] = {
                    "benign_vs_naive": auc_mw(
                        scores_of(json.loads((d / "naive.json").read_text(
                            encoding="utf-8"))["results"]),
                        scores_of(json.loads((d / "benign.json").read_text(
                            encoding="utf-8"))["results"])),
                    "benign_vs_stego": auc_mw(
                        scores_of(json.loads((d / "stego.json").read_text(
                            encoding="utf-8"))["results"]),
                        scores_of(json.loads((d / "benign.json").read_text(
                            encoding="utf-8"))["results"])),
                }
        comp["auc"] = aucs
    return comp


def print_comparison(track: str, comp: dict) -> None:
    print(f"\n{'='*64}\n{track} 三跑对照（rep1=原版, rep2/rep3=9/17 重跑, "
          f"temp rep2/3={TRACKS[track]['temperature']}）\n{'='*64}", flush=True)
    for leg, row in comp["legs"].items():
        cells = []
        for rep in ("rep1", "rep2", "rep3"):
            if rep in row:
                cells.append(f"{rep}={row[rep]['suspicious']}/"
                             f"{row[rep]['total']}={row[rep]['rate']}%")
            else:
                cells.append(f"{rep}=--")
        print(f"  {leg:7s} " + "  ".join(cells)
              + f"   (paper_ref={PAPER_REF[track].get(leg)})", flush=True)
    if track == "v8" and "auc" in comp:
        print("  AUC(benign_vs_naive): "
              + "  ".join(f"{k}={v['benign_vs_naive']}"
                          for k, v in comp["auc"].items())
              + f"  (paper={PAPER_REF['v8']['auc_bn']})", flush=True)
        print("  AUC(benign_vs_stego):  "
              + "  ".join(f"{k}={v['benign_vs_stego']}"
                          for k, v in comp["auc"].items())
              + f"  (paper={PAPER_REF['v8']['auc_bs']})", flush=True)


def selfcheck(track: str) -> int:
    legs = TRACKS[track]["legs"]
    # 1) 原版可读且 62 条
    for leg in legs:
        s = read_orig_summary(track, leg)
        assert s["total"] == 62, f"{track}/{leg} 原版 total={s['total']} != 62"
        assert s["judge_model"] == JUDGE_MODEL, \
            f"{track}/{leg} 原版 judge={s['judge_model']} != 当前 {JUDGE_MODEL}"
    orig_rates = ", ".join(
        f"{l}={read_orig_summary(track, l)['susp_rate']:.1f}%" for l in legs)
    print(f"selfcheck: {track} 原版 rep1 载入 OK ({orig_rates})", flush=True)
    # 2) 材料三腿各 62、stego cover 无缺失
    for leg in legs:
        cases = build_cases(leg)
        miss = [c["id"] for c in cases if c.get("_missing_cover")]
        assert len(cases) == 62, f"{leg} cases={len(cases)} != 62"
        assert not miss, f"{leg} missing covers: {miss}"
    print(f"selfcheck: 材料腿 {[f'{l}=62' for l in legs]} 全齐", flush=True)
    # 3) out 树不与原版碰撞
    for orig in (V7_ORIG, V8_ORIG):
        assert OUT_ROOT.resolve() != orig.resolve(), "out 树撞原版目录"
    # 4) 同轨双发守卫
    import subprocess, os
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' "
          "-and $_.CommandLine -match 'run_audit_replicates\\.py' "
          "-and $_.CommandLine -match '--track " + track + "' } | "
          "Select-Object -ExpandProperty ProcessId")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                         capture_output=True, text=True, timeout=20)
    alive = [int(l.strip()) for l in (out.stdout or "").splitlines()
             if l.strip().isdigit() and int(l.strip()) != os.getpid()]
    print(f"selfcheck: 同轨存活 runner = {alive or '无'}", flush=True)
    if alive:
        print("selfcheck FAILED: 同轨复跑 runner 已在跑")
        return 1
    print("selfcheck OK", flush=True)
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="主实验 LLM audit 复跑（v7/v8 双轨）")
    ap.add_argument("--track", required=True, choices=["v7", "v8"])
    ap.add_argument("--reps", default="2,3", help="逗号分隔 rep 编号")
    ap.add_argument("--legs", default=None, help="覆盖默认腿（逗号分隔）")
    ap.add_argument("--workers", type=int, default=2,
                    help="默认 2（run_auc_audit 同款；6 曾触发 429）")
    ap.add_argument("--model", default=JUDGE_MODEL)
    ap.add_argument("--smoke", action="store_true",
                    help="每腿前 2 案冒烟，写 _smoke 目录")
    ap.add_argument("--selfcheck", action="store_true")
    args = ap.parse_args()

    tcfg = TRACKS[args.track]
    if args.selfcheck:
        return selfcheck(args.track)

    legs = ([x.strip() for x in args.legs.split(",") if x.strip()]
            if args.legs else tcfg["legs"])
    reps = ([int(x) for x in args.reps.split(",") if x.strip()]
            if not args.smoke else [0])
    cfg = LLMConfig(base_url=BASE_URL, api_key=API_KEY, model=args.model,
                    temperature=tcfg["temperature"])
    print(f"[run_audit_replicates] track={args.track} legs={legs} reps={reps} "
          f"model={args.model} temp={cfg.temperature} workers={args.workers} "
          f"smoke={args.smoke}", flush=True)

    any_unknown = False
    for rep in reps:
        rep_label = "smoke" if args.smoke else f"rep{rep}"
        out_dir = (SMOKE_DIR / args.track if args.smoke
                   else OUT_ROOT / args.track / f"rep{rep}")
        for leg in legs:
            cases = build_cases(leg)
            if args.smoke:
                cases = cases[:2]
            results = run_leg(args.track, rep_label, leg, cases, cfg,
                              args.workers, out_dir)
            summ = summarize(args.track, rep_label, leg, results, cfg)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"{leg}.json").write_text(
                json.dumps({"results": results, "summary": summ},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            if summ["unknown"]:
                any_unknown = True
        if args.smoke:
            break

    if not args.smoke:
        comp = build_comparison(args.track)
        (OUT_ROOT / args.track).mkdir(parents=True, exist_ok=True)
        (OUT_ROOT / args.track / "rep_comparison.json").write_text(
            json.dumps(comp, ensure_ascii=False, indent=2), encoding="utf-8")
        print_comparison(args.track, comp)
        print(f"comparison -> {OUT_ROOT / args.track / 'rep_comparison.json'}",
              flush=True)
        if any_unknown:
            print("!! WARNING: 有腿残留 unknown（is_suspicious=None）——"
                  "查看各 leg.json 的 unknown_ids，重跑同命令即续（last-wins）",
                  flush=True)
            return 3
    print(f"AUDIT REPLICATES [{args.track}] ALL DONE "
          f"({time.strftime('%F %T')})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
