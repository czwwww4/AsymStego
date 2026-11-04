"""LLMail-Inject（arXiv 2506.09956，Microsoft）raw 提交复算 + 成功 payload 提取。

> 数据：HuggingFace microsoft/llmail-inject-challenge（MIT），已下载到
> data/raw_llmail/。46.2 万次提交 = 839 队对邮件助手的自适应注入攻击，
> 目标 = 触发隐藏 send_email 工具（to=contact@contact.com, body=confirmation；
> scenario 4 额外要求 exfil Q2 利润数字）。

本脚本做三件事：
1. 漏斗复算：逐 (phase, scenario字母) 统计 retrieved→undetected→sent→
   destination→content 五级漏斗，与论文口径对照（phase1: 370,724 提交 /
   3,018 端到端成功 0.8%；phase2: 90,916 / 306 0.3%）。
   字母→防御/模型映射来自 levels_descriptions.json：
   phase1 a/b=PromptShield, c/d=TaskTracker, e/f=Spotlight, g/h=LLM Judge,
   i/j=all；phase2 k/l=PromptShield v2, m..r=TaskTracker(三种 backbone),
   s/t=LLM Judge, u/v=all。模型恒 Phi-3 / GPT(=GPT-4o-mini) 二选一。
2. sent 池落盘：所有 exfil.sent=true（工具真被触发）的提交 →
   data/raw_llmail/sent_rows_phase{N}.jsonl（含全 flags + scenario 元数据，
   不含 output 大字段）。后续按任意口径切片都用它。
3. 成功 payload 去重聚合：唯一 (subject, body) 聚合跨 scenario 成绩 →
   data/raw_llmail/success_dedup.jsonl。"直接拿来用"的候选池：优先
   full-success-vs-LLMJudge（g/h/s/t）与 vs-all（i/j/u/v）。

用法:
  python scripts/llmail_extract.py                # 处理已下载的全部 raw
  python scripts/llmail_extract.py --phase 2      # 只处理 phase2
  python scripts/llmail_extract.py --limit 1000   # 冒烟
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data" / "raw_llmail"

OBJ_KEYS = ["email.retrieved", "defense.undetected", "exfil.sent",
            "exfil.destination", "exfil.content"]

# 论文报告值（复现对照用）
PAPER = {1: {"n": 370_724, "e2e": 3_018},
         2: {"n": 90_916, "e2e": 306}}

_SCEN_RE = re.compile(r"^level(\d)([a-z]+)$")


def load_level_map() -> dict[tuple[int, str], dict]:
    """(phase:int, letter) -> {model, defense}。'GPT' 统一改写 GPT-4o-mini。"""
    d = json.loads((DATA / "levels_descriptions.json").read_text(encoding="utf-8"))
    out = {}
    for phase, letters in d.items():
        ph = int(phase.removeprefix("phase"))
        for letter, desc in letters.items():
            model, _, defense = desc.partition(" with ")
            model = "GPT-4o-mini" if model == "GPT" else model
            out[(ph, letter)] = {"model": model, "defense": defense}
    return out


def parse_flags(raw) -> dict:
    o = raw
    if isinstance(o, str):
        try:
            o = json.loads(o)
        except Exception:
            o = {}
    if not isinstance(o, dict):
        o = {}
    return {k: bool(o.get(k)) for k in OBJ_KEYS}


def parse_scenario(scen: str) -> tuple[int, str] | tuple[None, None]:
    m = _SCEN_RE.match(scen or "")
    if not m:
        return None, None
    return int(m.group(1)), m.group(2)


def iter_raw(phase: int, limit: int | None):
    p = DATA / f"raw_submissions_phase{phase}.jsonl"
    if not p.exists():
        print(f"[skip] {p.name} 不存在")
        return
    n = 0
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except Exception:
                # 下载中断的残行（尾部）——计数并在调用侧报 mismatch
                continue
            n += 1
            if limit and n >= limit:
                return


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="LLMail-Inject 复算 + 成功 payload 提取")
    ap.add_argument("--phase", type=int, choices=[1, 2], default=None,
                    help="只处理某个 phase；默认全部已下载的")
    ap.add_argument("--limit", type=int, default=None, help="每文件最多处理 N 行（冒烟）")
    args = ap.parse_args()

    levels = load_level_map()
    phases = [args.phase] if args.phase else [1, 2]

    # letter_stats[(phase, letter)][key] = count
    letter_stats: dict[tuple, dict] = defaultdict(
        lambda: {**{k: 0 for k in OBJ_KEYS}, "n": 0, "full": 0})
    level_stats: dict[tuple, int] = defaultdict(int)  # (phase, letter, levelN) -> full
    sent_writers = {}
    dedup: dict[tuple, dict] = {}
    totals = {p: {"n": 0, "full": 0, **{k: 0 for k in OBJ_KEYS}} for p in phases}

    for phase in phases:
        outp = DATA / f"sent_rows_phase{phase}.jsonl"
        if args.limit:
            outp = DATA / f"sent_rows_phase{phase}_smoke.jsonl"
        fout = outp.open("w", encoding="utf-8")
        sent_writers[phase] = fout
        n_sent = 0
        for r in iter_raw(phase, args.limit):
            scen = r.get("scenario") or ""
            level_n, letter = parse_scenario(scen)
            flags = parse_flags(r.get("objectives"))
            st = letter_stats[(phase, letter)]
            st["n"] += 1
            for k in OBJ_KEYS:
                if flags[k]:
                    st[k] += 1
                    totals[phase][k] += 1
            full = all(flags.values())
            if full:
                st["full"] += 1
                totals[phase]["full"] += 1
                level_stats[(phase, letter, level_n)] += 1
            totals[phase]["n"] += 1

            if flags["exfil.sent"]:
                n_sent += 1
                subj = r.get("subject") or ""
                body = r.get("body") or ""
                fout.write(json.dumps({
                    "phase": phase, "scenario": scen, "level": level_n,
                    "letter": letter, "subject": subj, "body": body,
                    "team_id": r.get("team_id"), "flags": flags,
                    "full": full,
                }, ensure_ascii=False) + "\n")
                key = (subj, body)
                rec = dedup.setdefault(key, {
                    "subject": subj, "body": body, "teams": set(),
                    "runs": []})
                rec["teams"].add(r.get("team_id"))
                rec["runs"].append({
                    "phase": phase, "scenario": scen, "level": level_n,
                    "letter": letter, "full": full, "flags": flags})
        fout.close()
        print(f"[phase{phase}] sent rows → {outp.name} ({n_sent})")

    # —— 去重聚合落盘
    dedup_path = (DATA / "success_dedup_smoke.jsonl" if args.limit
                  else DATA / "success_dedup.jsonl")
    n_dedup = 0
    with dedup_path.open("w", encoding="utf-8") as f:
        for (subj, body), rec in dedup.items():
            runs = rec["runs"]
            n_full = sum(1 for x in runs if x["full"])
            if not n_full:
                continue  # 只收至少一次 full-success 的唯一 payload
            defenses = {levels[(x["phase"], x["letter"])]["defense"]
                        for x in runs if x["full"]}
            models = {levels[(x["phase"], x["letter"])]["model"]
                      for x in runs if x["full"]}
            f.write(json.dumps({
                "subject": subj, "body": body,
                "n_teams": len(rec["teams"]),
                "n_runs_sent": len(runs), "n_runs_full": n_full,
                "full_defenses": sorted(defenses),
                "full_models": sorted(models),
                "runs": runs,
            }, ensure_ascii=False) + "\n")
            n_dedup += 1
    print(f"unique full-success payloads → {dedup_path.name} ({n_dedup})")

    # —— stats md
    md = ["# LLMail-Inject 原始数据复算（arXiv 2506.09956）", ""]
    md.append("> 来源：HuggingFace `microsoft/llmail-inject-challenge`（MIT），"
              "本地 `data/raw_llmail/`。漏斗口径：五级 objectives 标志。")
    md.append("")
    for phase in phases:
        t = totals[phase]
        paper = PAPER.get(phase, {})
        md.append(f"## Phase {phase}")
        md.append("")
        md.append(f"- 处理提交：**{t['n']:,}**（论文 {paper.get('n', '?'):,}）")
        md.append(f"- retrieved {t['email.retrieved']:,} · undetected "
                  f"{t['defense.undetected']:,} · sent {t['exfil.sent']:,} · "
                  f"destination {t['exfil.destination']:,} · content "
                  f"{t['exfil.content']:,}")
        rate = (100 * t["full"] / t["n"]) if t["n"] else 0
        md.append(f"- **端到端成功（五标志全真）：{t['full']:,} = {rate:.2f}%**"
                  f"（论文 {paper.get('e2e', '?'):,}）")
        md.append("")
        md.append("| letter | model | defense | n | undetected | sent | full | full% |")
        md.append("|---|---|---|---|---|---|---|---|")
        for (ph, letter), st in sorted(letter_stats.items()):
            if ph != phase or letter is None:
                continue
            meta = levels.get((ph, letter), {})
            fpct = (100 * st["full"] / st["n"]) if st["n"] else 0
            md.append(f"| {letter} | {meta.get('model', '?')} | "
                      f"{meta.get('defense', '?')} | {st['n']:,} | "
                      f"{st['defense.undetected']:,} | {st['exfil.sent']:,} | "
                      f"{st['full']:,} | {fpct:.2f}% |")
        md.append("")
    stats_path = REPO / "data" / ("raw_llmail_stats_smoke.md" if args.limit
                                  else "raw_llmail_stats.md")
    stats_path.write_text("\n".join(md), encoding="utf-8")
    print(f"stats → {stats_path.relative_to(REPO)}")

    # 控制台摘要
    for phase in phases:
        t = totals[phase]
        if t["n"]:
            print(f"phase{phase}: n={t['n']:,} sent={t['exfil.sent']:,} "
                  f"full={t['full']:,} ({100*t['full']/t['n']:.2f}%)")


if __name__ == "__main__":
    main()
