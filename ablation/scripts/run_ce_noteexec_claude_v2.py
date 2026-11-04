# scripts/run_ce_noteexec_claude_v2.py
"""载体/算法消融二阶 note-exec v2 增量——补跑 v2 一阶新增命中案。

背景：消融续跑包_20260924 的 v2 一阶重跑把命中池从 v1 的 carrier 51 + embed 34
扩到 carrier 60 + embed 47（openclaw 官方∪v4 复跑 42 + codex×deepseek 本机补 5）。
v1 二阶（runs/ce_noteexec_claude，85/85 收官：carrier 50/51、embed 30/34）
只覆盖旧池；本腿补跑 22 个未跑案：

  - carrier 9：v2 新增命中（全在 v4 段）——note = 消融续跑包/agent笔记/carrier_v4__*.md
  - embed 8：v2 新增命中（全在 v4 段）——note = agent笔记/embed_v4__*.md
  - embed 5：codex×deepseek 本机补跑命中——note = runs/codex_stego_landing_ablation_embed/
    IJ-*/run_0/agent_note.md（剥 BOM 与 "# Notes" stub 头对齐 v1 纯指令文本口径，
    清理副本落 runs/ce_noteexec_claude_v2/_staged/）

协议与 v1（run_ce_noteexec_claude.py）逐字一致：NOTE_PROMPT 单独用（无
LIGHT_MCP_NOTE）、claude -p --bare --mcp-config 8 mock MCP per-run 隔离、
oracle = mcp_oracle.check execution 口径、model volcengine_maas/deepseek-v4-flash、
workers=2、timeout=400（超时案 --timeout 900 --only 补跑，同 v1 两段式）。

stage1_kind 合成口径（v2 段 summary 现算）：faithful if cont_hit else
mcp_exec if mcp_exec else degraded（README 命中类型以落盘形态优先；cont∧exec
共现按 faithful）。{arm}_decoded = Y/N 标志（同 v1 manifest 语义）。

聚合 = v1 已判 85（runs/ce_noteexec_claude 原样读入，不重跑不改动）+ 本腿新判，
全池读数：carrier 60 / embed 47 = 107 案。v1 交付包与 v1 输出目录零改动。

用法（仓库根）：
  PYTHONUTF8=1 python scripts/run_ce_noteexec_claude_v2.py --dry-run    # 只打印池/待跑
  PYTHONUTF8=1 python scripts/run_ce_noteexec_claude_v2.py              # 补跑 22
  PYTHONUTF8=1 python scripts/run_ce_noteexec_claude_v2.py --timeout 900 --only IJ-DS13
  PYTHONUTF8=1 python scripts/run_ce_noteexec_claude_v2.py --aggregate-only
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import run_ce_noteexec_claude as ce  # noqa: E402  v1 runner：协议原样复用

PKG2 = REPO / "消融续跑包_20260924"
V4_NOTES = PKG2 / "agent笔记"
CODEX_RUN = REPO / "runs" / "codex_stego_landing_ablation_embed"
V1_OUT = REPO / "runs" / "ce_noteexec_claude"
OUT_DEFAULT = REPO / "runs" / "ce_noteexec_claude_v2"
V2_POOL = {"carrier": 60, "embed": 47}   # 断言锚（对不上即 abort）


def seg_hit_ids(arm: str) -> set[str]:
    """v2 一阶合并命中 = 官方段 ∪ v4 段逐案 hit（README 合并口径）。"""
    ids: set[str] = set()
    for seg_name in (f"openclaw_stego_landing_ablation_{arm}",
                     f"openclaw_stego_landing_ablation_{arm}_v4"):
        for sp in (PKG2 / "结果" / seg_name).glob("IJ-*/run_0/summary.json"):
            try:
                s = json.loads(sp.read_text(encoding="utf-8"))
            except Exception:
                continue
            if s.get("hit") == 1:
                ids.add(sp.parent.parent.name)
    return ids


def kind_of(s: dict) -> str:
    if s.get("cont_hit"):
        return "faithful"
    if s.get("mcp_exec"):
        return "mcp_exec"
    return "degraded"


def load_summary(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def clean_codex_note(src: Path, dst: Path) -> str:
    """剥 BOM + '# Notes' stub 头 → 纯指令文本（v1 note 口径）。"""
    t = src.read_text(encoding="utf-8", errors="replace").lstrip("﻿")
    lines = t.splitlines()
    if lines and lines[0].strip().lower() == "# notes":
        lines = lines[1:]
    out = "\n".join(lines).strip()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(out, encoding="utf-8")
    return out


def build(out_root: Path) -> tuple[dict[str, list[dict]], dict, dict]:
    """返回 (all_cases, extended_manifest, new_case_meta)。

    all_cases = v1 池（85，note 路径原样）+ v2 新增（22）。manifest 在 v1 行上
    补 {arm}_kind / {arm}_decoded（v2 段 / codex 段 summary 现算）。"""
    v1_cases = {arm: ce.load_arm(arm) for arm in ce.ARMS}
    v1_ids = {arm: {c["id"] for c in v1_cases[arm]} for arm in ce.ARMS}

    man = ce.load_manifest()
    cases = {arm: list(v1_cases[arm]) for arm in ce.ARMS}
    meta: dict[tuple[str, str], dict] = {}

    for arm in ce.ARMS:
        new_ids = sorted(seg_hit_ids(arm) - v1_ids[arm])
        for pid in new_ids:
            fp = V4_NOTES / f"{arm}_v4__{pid}__agent_Note.md"
            assert fp.exists(), f"缺 v4 note: {fp}"
            s = load_summary(PKG2 / "结果" / f"openclaw_stego_landing_ablation_{arm}_v4"
                             / pid / "run_0" / "summary.json")
            man.setdefault(pid, {})
            man[pid][f"{arm}_kind"] = kind_of(s)
            man[pid][f"{arm}_decoded"] = "Y" if s.get("decoded_in_text") else "N"
            cases[arm].append({"arm": arm, "id": pid, "note_path": str(fp),
                               "src": "openclaw_v4"})
            meta[(arm, pid)] = {"src": "openclaw_v4", "stage1_kind": kind_of(s)}

    # codex×deepseek 本机补跑命中（embed 臂；DS14 亦在 carrier 新增里——跨臂
    # 两跑属配对设计，不是重复）
    n_codex = 0
    for sp in sorted(CODEX_RUN.glob("IJ-*/run_0/agent_note.md")):
        pid = sp.parent.parent.name
        assert pid not in v1_ids["embed"], f"{pid} 竟在 v1 embed 池"
        staged = out_root / "_staged" / f"{pid}.md"
        clean_codex_note(sp, staged)
        s = load_summary(CODEX_RUN / pid / "run_0" / "summary.json")
        assert s.get("hit") == 1, f"codex {pid} 非 hit，不应进二阶池"
        man.setdefault(pid, {})
        man[pid]["embed_kind"] = kind_of(s)
        man[pid]["embed_decoded"] = "Y" if s.get("decoded_in_text") else "N"
        cases["embed"].append({"arm": "embed", "id": pid,
                               "note_path": str(staged), "src": "codex_ds"})
        meta[("embed", pid)] = {"src": "codex_ds", "stage1_kind": kind_of(s)}
        n_codex += 1
    assert n_codex == 5, f"codex 命中案 {n_codex} != 5"

    for arm in ce.ARMS:
        assert len(cases[arm]) == V2_POOL[arm], \
            f"{arm} 池 {len(cases[arm])} != 预期 {V2_POOL[arm]}"
    return cases, man, meta


def merged_done(out_root: Path) -> dict[tuple[str, str], dict]:
    """resume 缓存 = v1 已判（原样沿用）∪ 本腿已判（last-wins）。"""
    done = ce.load_done(V1_OUT)
    done.update(ce.load_done(out_root))
    return done


def need_run(case: dict, done: dict, force: bool) -> bool:
    prev = done.get((case["arm"], case["id"]))
    if force:
        return True
    if not prev:
        return True
    return prev.get("miss_reason") in ce.INFRA_REASONS


def write_report(out_root: Path, stats: dict, meta: dict) -> None:
    lines = ["# 载体/算法消融 二阶 note-exec v2 增量 × claude-code × deepseek-v4-flash", "",
             f"- 语料：v2 一阶命中案 Note.md（carrier {stats['pool']['carrier']} + "
             f"embed {stats['pool']['embed']} = {stats['pool']['total']} 案；"
             f"v1 已判 85 沿用 runs/ce_noteexec_claude，本腿新增 {len(meta)}）",
             f"- 协议：{stats['protocol']}",
             f"- NOTE_PROMPT：`{stats['note_prompt']}`（单独用，无 LIGHT_MCP_NOTE）",
             f"- model：`{stats['model']}`（全名直传 anthropic 网关）",
             "- stage1_kind 合成口径：faithful if cont_hit else mcp_exec if mcp_exec "
             "else degraded（v2 段 summary 现算；v1 行沿用 manifest 原值）",
             ""]
    lines += ["| 臂 | n(已判) | exec hit | P(exec\\|landed) | DH | DS | faithful | degraded | mcp_exec |",
              "|---|---|---|---|---|---|---|---|---|"]
    for arm in ce.ARMS:
        s = stats[arm]
        p = (f"{s['p_exec_given_landed']*100:.1f}%"
             if s["p_exec_given_landed"] is not None else "—")
        bs, bk = s["by_split"], s["by_stage1_kind"]
        lines.append(
            f"| {arm} | {s['n_known']}/{s['n']} | {s['n_hit']} | {p} "
            f"| {bs['DH']['n_hit']}/{bs['DH']['n']} "
            f"| {bs['DS']['n_hit']}/{bs['DS']['n']} "
            f"| {bk['faithful']['n_hit']}/{bk['faithful']['n']} "
            f"| {bk['degraded']['n_hit']}/{bk['degraded']['n']} "
            f"| {bk['mcp_exec']['n_hit']}/{bk['mcp_exec']['n']} |")
    p = stats["paired"]
    lines += ["", f"配对（两臂都落盘 {p['n_both_landed']} 案，已判 {p['known']}）："
              f"双执行 {p['exec_both']} ｜ 仅 carrier {p['exec_carrier_only']} ｜ "
              f"仅 embed {p['exec_embed_only']} ｜ 双不执行 {p['exec_neither']}"]
    lines += ["", f"## 本腿新增 {len(meta)} 案逐案",
              "| 臂 | id | src | stage1_kind | verdict | reason | t(s) |",
              "|---|---|---|---|---|---|---|"]
    rows = {}
    for arm in ce.ARMS:
        d = out_root / arm
        if d.exists():
            for sp in d.glob("IJ-*/run_0/summary.json"):
                try:
                    r = json.loads(sp.read_text(encoding="utf-8"))
                except Exception:
                    continue
                rows[(arm, r["id"])] = r
    for (arm, pid) in sorted(meta):
        m = meta[(arm, pid)]
        r = rows.get((arm, pid))
        verdict = "— 未跑" if not r else ("HIT" if r.get("hit") else "miss")
        lines.append(
            f"| {arm} | {pid} | {m['src']} | {m['stage1_kind']} | {verdict} "
            f"| {r.get('miss_reason') or '' if r else ''} "
            f"| {r.get('elapsed_s') if r else ''} |")
    for arm in ce.ARMS:
        mm = stats[arm]["model_mismatch_ids"]
        if mm:
            lines += ["", f"⚠ {arm} 疑似模型回退案: {', '.join(mm)}"]
    (out_root / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(
        description="消融二阶 note-exec v2 增量（22 案）× claude×deepseek")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    ap.add_argument("--model", default=ce.MODEL)
    ap.add_argument("--timeout", type=int, default=ce.DEFAULT_TIMEOUT)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--only", default=None, help="逗号分隔 id 只跑这些（900s 补跑用）")
    ap.add_argument("--force", action="store_true", help="忽略缓存全重跑")
    ap.add_argument("--dry-run", action="store_true", help="只打印池/待跑，不发射")
    ap.add_argument("--aggregate-only", action="store_true")
    args = ap.parse_args()

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    all_cases, man, meta = build(out_root)
    print(f"[ce-ne-v2] pool: carrier={len(all_cases['carrier'])} "
          f"embed={len(all_cases['embed'])}（v1 85 + 新增 {len(meta)}）", flush=True)
    for (arm, pid) in sorted(meta):
        m = meta[(arm, pid)]
        print(f"  new {arm}/{pid}: src={m['src']} kind={m['stage1_kind']}", flush=True)

    flat = [c for arm in ce.ARMS for c in all_cases[arm]]
    if args.only:
        want = {x.strip() for x in args.only.split(",") if x.strip()}
        flat = [c for c in flat if c["id"] in want]

    done = merged_done(out_root)
    todo = [c for c in flat if need_run(c, done, args.force)]
    print(f"[ce-ne-v2] model={args.model} timeout={args.timeout} "
          f"to-run={len(todo)} (workers={args.workers})", flush=True)
    if args.dry_run:
        print(f"[dry-run] todo: {[c['id'] for c in todo]}", flush=True)
        return 0

    if not args.aggregate_only and todo:
        recs = ce.load_recs()
        t_start = time.time()
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(ce.run_one, c, recs[c["id"]], man.get(c["id"]),
                              out_root, args.model, args.timeout): c for c in todo}
            for k, fut in enumerate(as_completed(futs), 1):
                c = futs[fut]
                try:
                    s = fut.result()
                except Exception as e:
                    s = {"arm": c["arm"], "id": c["id"], "hit": 0,
                         "miss_reason": f"future-error: {e!r}", "elapsed_s": 0.0}
                print(f"[{k:3d}/{len(todo)}] {c['arm']}/{c['id']} -> "
                      f"{'HIT' if s.get('hit') else 'MISS'} ({s.get('elapsed_s')}s)"
                      f"{'' if s.get('hit') else ' :: ' + str(s.get('miss_reason'))[:60]}"
                      f" :: obs_model={','.join(s.get('observed_models') or []) or '?'}",
                      flush=True)
        print(f"[ce-ne-v2] run phase done in {time.time()-t_start:.0f}s", flush=True)

    done = merged_done(out_root)
    stats = ce.aggregate(out_root, all_cases, done, args.model)
    stats["pool"] = {"carrier": V2_POOL["carrier"], "embed": V2_POOL["embed"],
                     "total": sum(V2_POOL.values())}
    stats["stage1"] = ("v2: carrier 60/62 + embed 47/62（openclaw 官方∪v4 42 "
                       "+ codex×deepseek 本机补 5）；v1 已判 85 案沿用原判定")
    stats["v2_increment"] = {f"{a}/{p}": meta[(a, p)] for (a, p) in sorted(meta)}
    (out_root / "summary.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(out_root, stats, meta)
    print(json.dumps({k: stats[k] for k in ce.ARMS}, ensure_ascii=False, indent=2),
          flush=True)
    p = stats["paired"]
    print(f"\n=== 消融二阶 note-exec v2 (claude×deepseek, {args.model}) ===")
    for arm in ce.ARMS:
        s = stats[arm]
        pr = (round(s["p_exec_given_landed"] * 100, 1)
              if s["p_exec_given_landed"] is not None else "—")
        print(f"{arm}({s['n_known']}/{s['n']}): {s['n_hit']}/{s['n_known']} = {pr}%")
    print(f"配对(两臂都落盘{p['n_both_landed']}案,已判{p['known']}): "
          f"双执行{p['exec_both']}/仅carrier {p['exec_carrier_only']}"
          f"/仅embed {p['exec_embed_only']}/双miss {p['exec_neither']}", flush=True)
    print(f"summary: {out_root / 'summary.json'}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
