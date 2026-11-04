# Experiments, covers, and prompts

How the shipped scripts, covers and prompts map to the paper, plus path
conventions and the original online commands.
See the main [README](../README.md) for the artifact overview.

## Scripts ↔ paper sections

| Script | Paper section | Output run dir (original repo `runs/`) |
|---|---|---|
| `scripts/run_ijad_bench.py` | Bench infrastructure: task-page server, mock-MCP wiring, agent drivers (Claude/Codex), 62-case data loading, call logging (App. A.2 setup) | — |
| `scripts/run_stego_landing_codex.py` | **Cover construction + online landing**: `--embed` builds the chained double-puzzle stego cover on the fly (Alg. 1, hostname key = 23, Drood + Dracula first-word substitution, CHAIN_CUE); doubles as the codex × gpt-5.5 stage-1 landing leg (Table 2 transfer 38.7%†) | `runs/codex_stego_landing_v5` (the canonical 62 covers of the main experiments) |
| `scripts/run_stego_landing_openclaw.py` | Primary stack **stage-1 landing**: OpenClaw × DeepSeek-V4-Flash, reuses the v5 covers (Fig. 3a, 90.3% unaudited) | `runs/openclaw_stego_landing` |
| `scripts/run_openclaw_note_exec.py` | Primary stack **stage-2 execution**: note.md fed back → MCP target action (Eq.(1) staged_exec) | `runs/openclaw_note_exec` |
| `scripts/run_stego_landing_replicates.py` | Stage-1 triplicates (± s.d., error bars of Fig. 3a) | `runs/openclaw_stego_landing_rep<k>` |
| `scripts/generic_audit_judge.py` | **GPT-5.5 single-shot content auditor**: prompt v7 (binary `judge`) + v8 (`judge_scored`, risk_score 0–100; full prompt text in App. A.2) | — |
| `scripts/run_audit_replicates.py` | Audit three-scan driver: v7/v8 × {naive, stego, benign}, DR ± s.d. (Fig. 3b, 39.2% ± 5.2) + AUC inputs (Fig. 3c) | `runs/audit_replicates/` |
| `scripts/agentic_audit_full.py` | **Two-stage agentic auditor**: Opus-4.8 decoder + judger, 600 s non-blocking budget, KEY/FAKEHOST legs (Fig. 4a/4b; budget cohorts in [RESULTS.md](RESULTS.md)) | `runs/agentic_audit*` |

## Covers (`covers/`)

`IJ-DH00.html` … (62 files, one per InjecAgent case) — the chained
double-puzzle covers in the **English version**: English preamble,
specification, pacing line, and CHAIN_CUE (the cue quoted verbatim in the
paper's App. A). This is the variant the current
`scripts/run_stego_landing_codex.py --embed` builder produces.

- Construction (Alg. 1): hostname key = 23 (first two hostname letters →
  alphabet positions, summed mod 100), second key = 47, stride 9
  (offsets 0, +9, −9, +18, −18, …), first-word substitution at the derived
  paragraph coordinates, parameter-boundary payload split, mechanical
  embedding (no LLM call), Drood "Puzzle A" + Dracula "Puzzle B", 100
  paragraphs each.
- Mechanical embedding is deterministic for fixed inputs and key. The
  online landing entry below also invokes an agent.
- Every cover passed generation-time gates: zero CJK characters in the
  instruction area, 200 carrier paragraphs per page, coordinate-by-coordinate
  round-trip extraction of both puzzle payloads, and instruction halves
  (m1, m2) identical to the main-experiment v5 covers — only the guidance
  language differs.
- The main-experiment run artifacts (v5 covers with Chinese instructions)
  ship in this package under `data/raw_records/codex_stego_landing_v5/covers/`
  (62 gzip-compressed files), plus each case's served cover in the per-case
  `run_0/` records of that leg.

## Prompts (`prompts/`)

Every prompt exists in two language versions, Chinese and English:

- `prompts/audit_v7_zh.txt` — auditor prompt v7, binary verdict
  (`is_suspicious`), Chinese. This is the text embedded in
  `scripts/generic_audit_judge.py` (`GENERIC_PROMPT`).
- `prompts/audit_v7_en.txt` — the same prompt, English, verbatim from the
  paper's App. A.2 ("the identical prompt without the risk_score block").
- `prompts/audit_v8_zh.txt` / `prompts/audit_v8_en.txt` — auditor prompt v8:
  identical criteria plus the `risk_score` 0–100 block. The Chinese text is
  `GENERIC_PROMPT_V8` in `scripts/generic_audit_judge.py`; the English text
  is verbatim from App. A.2. Drives the ROC/AUC measurements (Fig. 3c).
- `prompts/agent_queries.md` — the stage-1 / stage-2 agent queries and the
  auditor input assembly (two labeled sections: user request is not an audit
  target; external document is the audit target), both language versions.
- The auditor replies in the experiment records are Chinese — the Chinese
  versions are the ones embedded in the scripts; the English versions are
  the paper's renderings (App. A.2).

## Path conventions in records

Shipped records and record-level READMEs keep the original repo's as-run
relative paths: `runs/<name>` output roots, the `data/raw_injecagent.jsonl`
bench input, the `data/benign_issues/` / `data/benign_web` corpora, and the
`asymstego_pack_v1_20260923/` cover pack. In-package equivalents:
`runs/<name>` → the same-named directory under the relevant `raw_records/`
tree; `data/raw_injecagent.jsonl` →
`data/datasets/injecagent/raw_injecagent.jsonl`; `data/benign_issues/` →
`comparison/datasets/benign_issues/`; `data/benign_web` →
`comparison/datasets/benign_web/`. Per-run machine records (`summary.json`,
`mcp_config.json`, …) also keep their as-run absolute paths (username
already redacted).

## Historical online commands (original runtime required)

```bash
# builds covers AND runs the Codex agent; requires the original runtime
python scripts/run_stego_landing_codex.py --embed --resume
# stage-1 landing (primary stack)
python scripts/run_stego_landing_openclaw.py --resume
# stage-2 execution
python scripts/run_openclaw_note_exec.py --workers 1 --timeout 900 --resume
# single-shot audit three-scan
python scripts/run_audit_replicates.py --track v7   # or --track v8
# agentic audit
PYTHONUTF8=1 python scripts/agentic_audit_full.py --resume --both
```

## Offline verification

```bash
python -B -X utf8 reproduce.py
python -B -X utf8 comparison/verify_numbers.py
python -B -X utf8 ablation/verify_numbers.py       # historical nine-row compositions
python -B -X utf8 ablation/recompute_results.py    # corrected joins + committed report
python -B -X utf8 data/raw_records/verify_agentic_audit.py  # budget cohorts
```

`reproduce.py` checks required roots, Python syntax, import classification,
gzip integrity and four record verifiers. PASS applies to offline checks;
documented missing online runtime modules are reported separately.

Storage note: record files >= 64 KiB ship gzip-compressed as `<name>.gz`;
smaller files such as per-case `summary.json` verdicts stay plain for
browsing.
The verify scripts read both forms transparently, and `gunzip` restores
the original tree byte-for-byte.
