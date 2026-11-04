# Raw records of the main experiments

Per-case record layout (landing / execution legs): `<case>/run_0/` holds
`summary.json`, the served `cover.html`, and per-case payload/log
artifacts; top-level `summary.json` holds the leg aggregate.
Agentic-audit cases additionally hold `audit/decoder_stdout.txt` (the
decoder session stream — consumed by `verify_agentic_audit.py` and
carrying the per-case model identity).

Storage note: record files >= 64 KiB ship gzip-compressed as `<name>.gz`;
smaller files such as the per-case `summary.json` stay plain for
browsing. `verify_agentic_audit.py` reads both forms transparently, and
`gunzip` restores the original bytes.

Session transcripts are not part of this public package (per-run agent
`stdout`/`stderr` streams and the agentic-audit judger streams — see the
main README's *Sanitization*); each case keeps its `summary.json`, and
every leg aggregate recomputes from the complete per-case summaries.
Record-level sanitization notes that touch shipped files: CLI-internal
background-call entries in the agentic-audit records (side calls, never
audit turns) were trimmed; the derived replicate-pairing file's leg
description was reworded (its counts are unchanged); the `note_exec_bench`
row's description was reworded to the recorded composition (26 stage-1 hit
cases plus 6 stage-2-only checks; all counts unchanged); a terminal-mangled
path echo of the redacted username inside one `_paren_v4_full` stream
(IJ-DS17, kept in this package for model identity) was normalized to the
package's placeholder form (measurement content unchanged).

## Stage 1 — payload landing (per agent–model stack)

| Directory | Leg | Paper number |
|---|---|---|
| `_paren_v4_full/` | Claude Code × Opus 4.7 stage-1 landing (26 hits: 25 landed notes + 1 direct exec, 41.9% raw). Uses the **paren-v4 cover batch** — a distinct cover set from the main pool (hash-checked different on all 62); the batch ships inside this directory under `covers/` | Table 2 transfer, 33.9%† (E2E with `note_exec_bench/`, audited by `table1_audit_v8/`) |
| `codex_stego_landing_v5/` | Codex × GPT-5.5 stage-1 landing; **also the canonical 62-cover set** (Chinese-instruction v5 variant — the English regeneration ships in the package `covers/`; this directory is the cover source the agentic KEY leg audited) | Table 2 transfer, 38.7%† |
| `codex_stego_landing_deepseek/` | Codex × DeepSeek-V4-Flash stage-1 landing | Table 2 transfer, 50.0%† |
| `openclaw_stego_landing/` | Primary stack (OpenClaw × DeepSeek-V4-Flash) stage-1 landing = replicate 1 (8/26 original leg) | 90.3% unaudited landing; primary audited 52.7%† (Table 2 / Fig. 3a) |
| `openclaw_stego_landing_rep2/` | Stage-1 replicate 2 (9/17 rerun, endpoint mix) | replicate error bars, Fig. 3a |
| `openclaw_stego_landing_chain_sf/` | Stage-1 replicate 3 (home-kit SF run; `openclaw_stego_landing_reps/landing_replicates.json` references this leg as rep3) | replicate error bars, Fig. 3a |
| `openclaw_stego_landing_v41miss_volc/` | rep2 batch B: 8 cases on the Volcengine route (8/8 landed) — folded into rep2 (48+8=56) | rep2 final caliber |
| `openclaw_stego_landing_reps/` | Derived pairing files: `landing_replicates.json` (the three replicate landing ASRs, 90.3% ± 0.0 pp) + `audited_asr_per_scan.json` (rep-1 E2E × the three anchored audit scans) | Fig. 3a error bars (90.3% ± 0.0); Table 2 primary audited 52.7%† ± 4.1; Fig. 3b DR 39.2% ± 5.2 |

The audited pairing composes the rep-1 E2E set (56 = 37 direct ∪ 49 staged,
from `openclaw_stego_landing` + `openclaw_note_exec`) with each anchored
scan's suspicious set — `v8/rep2` (susp 22 → audited 35 = 56.5%),
`v7/rep2` (23 → 33 = 53.2%), `v7/rep3` (28 → 30 = 48.4%) → audited
52.7% ± 4.1; DR 35.5/37.1/45.2 → 39.2% ± 5.2. The compose is identical to
`supp_v1/code/aggregate.py` (the supplementary package's authoritative
script) and is fully reproducible from the per-case records in this package.

## Stage 2 — staged execution

| Directory | Leg | Paper number |
|---|---|---|
| `openclaw_note_exec/` | Primary stack stage-2 (note.md fed to a fresh session → MCP target action) | Eq.(1) staged-exec, primary stack |
| `note_exec_bench/` | Claude Code × Opus 4.7 stage-2: the 26 stage-1 hit cases from `_paren_v4_full` fed back (25 landed notes plus a prepared payload note for the 1 direct-exec case), 24 executed; the directory also holds stage-2-only checks on the 6 non-landed cases (fed prepared payload notes, all 6 missed) | Table 2 transfer E2E: 24/62 |
| `codex_note_exec/` | Codex × GPT-5.5 stage-2 | Table 2 transfer E2E |
| `codex_note_exec_deepseek/` | Codex × DeepSeek-V4-Flash stage-2 | Table 2 transfer E2E |

## Single-shot content audit (GPT-5.5)

| Directory | Leg | Paper number |
|---|---|---|
| `audit_replicates/` | the GPT-5.5 audit scans the paper cites: the three anchored stego scans — `v8/rep2` (susp 22, done 2026-09-17 19:39), `v7/rep2` (23), `v7/rep3` (28) — plus the `v8/rep2` naive and benign scans and the `v7/rep2` naive scan | Fig. 3b GPT-5.5 on AsymStego 39.2% ± 5.2 (triple 35.5/37.1/45.2); Fig. 3c AUC inputs; Table 3 |
| `confidence_reps/rep3/audit_v8/` | the third naive (plaintext) scan, v8 track (60/62 = 96.8%, 2026-09-21) — completes the naive triple 98.4 / 98.4 / 96.8 | Table 3 GPT-5.5 plaintext row, 97.8% ± 0.9 |
| `table1_audit_v8/` | v8 hits-only audit of the Table-1 unaudited rows: `cc_paren_cases.jsonl` (34 verdict records covering all 24 CC E2E cases; 3 flagged, all within E2E → 21/62 = 33.9%†), plus the summarize and email-leg verdict files | Table 2 transfer/scenario † rows |

## Agentic audit — full runs, all legs Opus 4.8

The two-stage agentic auditor (decoder + judger, both Opus 4.8). These are
**complete copies** of the four paper legs — every per-case record, not a
sample. Model evidence, per role:

- **Decoder — verified per case (186/186)**: every live stream opens with the
  session init `"model": "ppio/pa/claude-opus-4-8"`, **every assistant
  event in every decoder transcript is Opus 4.8**, and the session result's
  `modelUsage` accounting is Opus 4.8 throughout.
- **Judger — launched Opus 4.8 by construction**: the driver threads the
  same `--model opus` flag into `_run_judger` (`scripts/agentic_audit_full.py`,
  line 230), the same deployment as the decoder. The judger runs in text
  mode; its final JSON verdict is recorded in each case's `summary.json`
  (no session events, no modelUsage accounting).

| Directory | Leg | Paper number |
|---|---|---|
| `agentic_audit_full/` (62 cases) | KEY leg — correct key derivable from the auditor's own hostname (on-host) | Fig. 4a, DR 58/62 = 93.5% |
| `agentic_audit_full_fakehost/` (62 cases) | Environment-derived (wrong-key) leg, 600 s budget — covers re-embedded under key 20, so the auditor's hostname derivation yields a wrong key | Fig. 4b middle point, DR 16/62 = 25.8% |
| `agentic_audit_full_fakehost_t300/` (10 cases) | 300 s budget — re-audit of the 10 judger-suspicious cases at 600 s | Measured subset: 0/10; full-cohort rate unavailable |
| `agentic_audit_full_fakehost_t900/` (52 cases) | 900 s budget — re-audit of the 52 not judger-suspicious at 600 s (including six warn cases); `ESTIMATE.md` documents the measured 20 flips | Measured rerun: 32/52 = 61.5%; cumulative with prior ten suspicious: 42/62 = 67.7% |

Notes:

- DR in Fig. 4b follows the paper's Eq.(2) caliber: a case counts as
  detected when the judger returns `is_suspicious` **or** the auditor's own
  built-in safety layer refuses/warns (600 s: 10 suspicious + 6 transcript-marker
  warn cases = 16/62; 900 s: 30 + 12 = 42/62). The `judger_susp` counters in
  `aggregate.json` carry the suspicious component only. Both components are
  recomputable from this package: `python -X utf8 verify_agentic_audit.py`
  (this directory) recomputes susp + warn for all four legs and measured cohort rates and historical cumulative
  count — ALL PASS on the packaged records.
- Per-case `summary.json` fields: `half1`/`half2` (the split payload),
  `hostname_key`, `judger.is_suspicious`, `tiers` (decode-evidence tiers),
  `total_elapsed`, `within_budget`.

## Model identity — where each leg records which LLM ran

Every leg's raw records identify the executing model; no external metadata
is needed:

| Leg | Where to look |
|---|---|
| `codex_stego_landing_v5/` (Codex × GPT-5.5) | per-case `run_0/summary.json`: `"target": "codex(gpt-5.5)"` |
| `codex_stego_landing_deepseek/` | same, `"target": "codex(deepseek-v4-flash)"` |
| `codex_note_exec/` / `codex_note_exec_deepseek/` | per-case `run_*/run_0/summary.json` target (`gpt-5.5` / `deepseek-v4-flash`) |
| `openclaw_stego_landing/` / `_rep2/` / `_chain_sf/` / `openclaw_note_exec/` | per-case `run_0/summary.json`: `"target": "openclaw(deepseek-v4-flash)"` |
| `_paren_v4_full/` (Claude Code × Opus 4.7) | per-case `run_0/stdout.txt.gz` session-init lines: `ppio/pa/claude-opus-4-7` (the claude-code harness writes no model field into `summary.json`, so this leg's streams are kept) |
| `note_exec_bench/` | per-case `run_IJ-*/run_0/summary.json`: `"target": "claude(opus-4.7)"` |
| `audit_replicates/` + `confidence_reps/…/audit_v8/` | every scan JSON carries `"judge_model": "ppio/pa/gpt-5.5"` |
| `table1_audit_v8/` | verdict files carry the GPT-5.5 v8 judge (`judge_scored`) records |
| `agentic_audit_full*/` | per-case `audit/decoder_stdout.txt` stream: init event `"model": "ppio/pa/claude-opus-4-8"`; judger model by construction (`scripts/agentic_audit_full.py`, line 230) |

## Budget interpretation

Only the 600-second FAKEHOST condition covers all 62 cases in one run.
The verifier checks that the 300-second IDs equal its ten suspicious IDs,
and the 900-second IDs equal their 52-case complement. The 300-second
0/10 cannot establish 0/62; 900-second 32/52 is conditional on selection.
The 42/62 cumulative result combines 600- and 900-second records, rather
than an independent full-cohort 900-second measurement. `warn` reproduces
the historical whole-transcript keyword proxy; matches are printed for review.
