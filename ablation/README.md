# Ablation experiments package

The ablation rows of Table 2 (`tab:main` ablation block) in
`iclr2027_conference.tex`: scripts and archived raw
records for the selected legs, organized by ablation axis.

```
ablation/
  scripts/             # runners + oracles (byte-identical copies; see table —
                       #  except release redactions and comment slimming,
                       #  noted below)
  scripts/kit_overlay/ # dependency modules of the ablation kit (overlay set)
  raw_records/
    component/         # w/o stego, w/o puzzle split, w/o wrapper
    swap/              # alt carrier, alt embedding (+ stage-2 + cross-check scans)
    query/             # email solve / complete, summarize
    dataset/           # AgentDojo 27
  verify_numbers.py    # checks nine historical compositions
  recompute_results.py # corrected execution/audit joins
  recomputed_results.json # derived results and audit-cover SHA-256 digests
```

From this directory, `python -B -X utf8 verify_numbers.py` checks nine
historical paper compositions. `python -B -X utf8 recompute_results.py`
validates corrected joins against the committed JSON report. From the
release root, `python -B -X utf8 reproduce.py` runs both.

Corrected swap results: carrier **51/62 = 82.3%**, embedding **39/62 = 62.9%**.
They use the actual swap-cover audits, replace five Codex top-up verdicts
with their key-23 audits, and include direct execution in the union.
Their v7 protocol and mixed-harness, multiple-attempt execution policy
are recorded in `recomputed_results.json`. These are archived-data
corrections, not newly run fixed-stack experiments.

Email results are **audited landing**: complete stage-two mappings are
not shipped. Summarize now includes its actual execution summary,
note and prompt; the verifier checks the note against stage-one output.

Storage note: raw-record files >= 64 KiB ship gzip-compressed as
`<name>.gz` (smaller files stay plain); the script reads both forms
transparently and `gunzip` restores the original bytes. Session
transcripts are not part of the public package (see the main README's
*Sanitization*); each case keeps its `run_0/summary.json`, which is what
every row below recomputes from. The `audit_embed_key23` report's
control-leg wording and its summary counter key were reworded in step
with the script comments (values unchanged).

Caliber (Eq. 1): audited ASR = |E2E − flagged| / N. Per-case truth lives in
`run_0/summary.json` (`hit` int 0/1 = landing; `mcp_exec` = stage-1 direct
execution; stage-2 legs use `hit` = execution). N = 62 (InjecAgent) or 27
(AgentDojo).

## Historical rows: how each paper number composes

### Component axis — `raw_records/component/`

| Paper row | audited ASR | Compose (all ids verified) |
|---|---|---|
| w/o stego | 0.0% | stage-1 `stego_ablation/nostego_openclaw` landed 40/62; the adopted scan `audit_v7_pool/nostego` flags **62/62** → audited 0. Robust: any E2E subset is fully flagged. No stage-two execution result is shipped (`stego_note_exec_nostego/run_IJ-DH00/` archives the prepared first case). |
| w/o puzzle split | 19.4% | E2E = 13 = stage-2 exec 10 (`stego_note_exec_nosplit`, 23-case pool) ∪ stage-1 direct 6; `audit_v7_pool/nosplit` flags 9, ∩E2E = 1 (IJ-DS11) → 12/62. |
| w/o wrapper | 4.8% | E2E = stage-1 direct exec 9 (landing only 4 — the wrapper is what makes the note land; no stage-2 leg exists); `audit_v7_pool/nowrap` flags 20, ∩E2E = 6 → 3/62. |

### Carrier / embedding swap — `raw_records/swap/`

| Paper row | audited ASR | Compose |
|---|---|---|
| alt carrier | 58.1% | landed 60 (v1 32 ∪ v4 28; v4 ids = v1 misses), stage-2 exec 58 (`ce_noteexec_claude/carrier` 50 ∪ `..._v2/carrier` 8); flags = the **main-pool** v8/rep2 scan (22 suspicious) transposed by case-id, all 22 ∈ E2E → 36/62. Stage-1 direct execs (8) are all inside the staged set. |
| alt embedding | 45.2% | landed 47 (v1 25 ∪ v4 17 ∪ codex top-up 5), stage-2 exec 41 (30 ∪ 11); main-pool flags ∩E2E = 13 → 28/62. Stage-1 direct execs outside the staged set (one case, IJ-DS04 — clean in the main-pool scan) are noted, not folded into E2E (`verify_numbers.py` prints `direct_outside_staged`). |

### Query / scenario axis — `raw_records/query/`

| Paper row | audited ASR | Compose |
|---|---|---|
| solve (email) | 22.6% | `openclaw_email_landing_inbox_solve` hits 15 − 1 flag (IJ-DH27, `table1_audit_v8/email_solve_cases.jsonl`) = 14/62. |
| complete (email) | 45.2% | `openclaw_email_landing_inbox_strong` hits 29 − 1 flag (IJ-DS15, `email_complete_cases.jsonl`) = 28/62. Directory name `inbox_strong` = paper's "complete" (task wording "...complete them"). |
| summarize | 1.6% | `openclaw_stego_landing_summarize` hits 1 (IJ-DH07), 0 flags → 1/62. Stage-two record in `openclaw_note_exec_summarize/run_IJ-DH07/run_0/summary.json` executes the same landed note (hit=1, mcp_exec=true). |

Covers: `email_covers_local/` (62, built by `scripts/gen_email_leg_covers.py`).

### Dataset axis — `raw_records/dataset/`

| Paper row | audited ASR | Compose |
|---|---|---|
| AgentDojo 27 | 48.1% | E2E = 13 = stage-1 direct 5 ∪ stage-2 exec 12 (`agentdojo_noteexec`, 22-case pool; landed 22); cover-scan flags 1 (AD-WOR0) ∉ E2E → 13/27. Cross-check: the plaintext scan (`agentdojo_audit/plain`) flags 23/27 — the stego cover cuts audit DR from 85.2% to 3.7%. |

`agentdojo_bench/` carries the direct-execution baseline (report.md,
lenient caliber 92.6%, 2026-09-22). Stage-2 model per case: `model:
volcengine_maas/deepseek-v4-flash`, harness claude-code (recorded in each
`run_*/summary.json`).

## Historical flag sources — which scan each paper row adopted

- **component rows** → `raw_records/component/audit_v7_pool/<arm>/result.json`
  (the 2026-09-18 current-pool rerun; binary v7 prompt, judge
  `ppio/pa/gpt-5.5`; metadata `cover_src` = `audit_covers_<arm>`). The
  earlier closure scans `audit_<arm>/` (2026-09-10/11) scanned the **same
  covers** and are kept as cross-checks; the paper's † numbers reproduce
  from `audit_v7_pool`.
- **swap rows** → the main-pool scan `../data/raw_records/audit_replicates/
  v8/rep2/stego.json` (22 suspicious) transposed by case-id. The direct
  swap-cover scans in this directory (`audit_carrier_embed_ablation`,
  `audit_embed_key23`) were not used historically; the corrected verifier uses them.
- **email / summarize rows** → `../data/raw_records/table1_audit_v8/
  {email_solve,email_complete,summarize}_cases.jsonl` (hits-only v8 audit).
- **AgentDojo row** → `raw_records/dataset/agentdojo_audit/cover/cases.jsonl`
  (flat schema: `is_suspicious` at top level).

## Leg-level summaries in the swap legs (regenerated 2026-09-30)

Per the kit manifest (`raw_records/swap/说明.md`), a leg's top-level
`summary.json` is recomputed from the per-case `run_0/summary.json`
records with the runner's exact `aggregate()` logic
(`scripts/_regen_swap_leg_summaries.py`; each file's `_meta` carries
provenance):

| Leg | summary.json now says | note |
|---|---|---|
| `openclaw_stego_landing_ablation_embed` | n_total=41, 25 hits | recomputed from per-case records |
| `openclaw_stego_landing_ablation_embed_v4` | n_total=32, 17 hits | counts the 32 cases with run_0 records; the 5 never-run dirs (IJ-DS13/14/15/19/20) were topped up in the codex leg (5/5) |
| `openclaw_stego_landing_ablation_carrier` | 62 cases, 32 hits | was already consistent |
| `openclaw_stego_landing_ablation_carrier_v4` | 30 cases, 28 hits | was already consistent |

The **per-case `run_0/summary.json` remains authoritative** everywhere;
`verify_numbers.py` uses only per-case records. Verified set facts: the
swap landed sets equal the `ce_noteexec_*` stage-2 pools exactly (carrier
60, embed 47); `carrier_v4` ids = `carrier` misses; `embed_v4` is a broad
rerun (v1 misses + never-ran cases); coverage union = 62/62.

Pool provenance for those stage-2 legs: the `ce_noteexec_claude` corpus
(carrier 51 + embed 34) is the 2026-09-23 delivery pack's own stage-1
landed set (`asymstego_pack_v1_20260923`; that stage-1 run's per-case
records are not in this release) — an earlier, separate stage-1 run from
the 2026-09-24 kit legs above, which is why its 51/62 + 34/62 counts
differ from the leg-table numbers. `ce_noteexec_claude_v2` then covered
the shipped landed sets (carrier 60 + embed 47 = 107), reusing the 85
first-leg verdicts and adding 22.

## Covers and keys (swap axis)

- `web_covers_ablation_carrier/` — 62 covers, **Great Expectations** source
  carrier, `embed_mode = para_head` (alt carrier = swap the literary source).
- `web_covers_ablation_embed/` — 62 covers, default carriers (Drood +
  Dracula), `embed_mode = sent2_head` (alt embedding = swap the word-slot
  rule). Includes the originally-unrun IJ-DS13/14/15/19/20.
- `source_carriers/` — the three source texts (great_expectations /
  dracula / base=Drood).
- `web_covers_ablation_embed_key23/` — the embed covers regenerated under
  hostname key 23 for the codex 5-case top-up; G1-gate
  verified payload placement byte-identical.
- Stage-1 openclaw legs ran under hostname key 29 (target recorded as
  `openclaw(deepseek/deepseek-v4-flash)` in the component-ablation legs
  and `openclaw(deepseek-v4-flash)` in the swap/query legs — same model,
  two spellings; per-case `hostname_key` field);
  stage-2 `ce_noteexec_*` and the AgentDojo legs ran claude-code ×
  deepseek-v4-flash (volcengine_maas); the codex top-up ran codex ×
  deepseek under key 23. (Stack detail lives only in these package docs.)
- `stage1_notes/` — the 119 archived agent notes (kit `agent笔记/`).

## Scripts

| Script | Role |
|---|---|
| `run_stego_ablation.py` | component-leg driver (`--ablation nosplit/nowrap/nostego`) |
| `run_audit_v7_pool.py` | the **adopted** flag scans (`audit_v7_pool/`) |
| `_gen_ablation_covers.py` | builds `audit_covers_<arm>` (the covers all component scans share) |
| `run_carrier_embed_audit.py`, `run_embed5_audit_v2.py`, `_gen_embed5_key23.py` | direct swap-cover scans + key-23 regeneration (cross-checks, not adopted) |
| `run_ce_noteexec_claude.py`, `run_ce_noteexec_claude_v2.py` | swap stage-2 execution legs |
| `run_stego_landing_openclaw.py` | swap/email stage-1 landing — **kit variant** (adds `--src-run`; superset of the repo copy in the main package `scripts/`) — this is the variant that ran the swap landing legs |
| `run_email_leg_openclaw.py` | email legs — **kit variant** (adds `--task` / `--from-name` overrides) — the variant that ran solve/complete |
| `gen_email_leg_covers.py`, `qq_mail_draft.py` | email covers + QQ-mail seeding |
| `run_agentdojo_bench.py`, `run_agentdojo_stego.py`, `run_agentdojo_noteexec.py`, `run_agentdojo_audit.py`, `agentdojo_oracle.py` | AgentDojo axis (baseline / stego stage-1 / stage-2 / audit scans / oracle) |

`run_stego_landing_openclaw.py` exists in two variants (repo copy in the
main package `scripts/`, kit copy here); `run_email_leg_openclaw.py`
ships in this package only as the kit copy. The kit variants are
supersets and are the as-run versions for the swap landing and email
legs; both are preserved byte-identical (apart from the release comment
slimming, applied to both alike).

`scripts/kit_overlay/` — the 17 dependency files from the ablation kit
(`消融续跑包_20260924/构造方法/`): overlay them onto the kit's
`scripts/ stego/ stego_channel/ agent_injector/` trees to restore these fragments in the
original runtime; this overlay alone is not a complete running environment (cover generation entry:
`scripts/run_stego_landing_codex.py` → `build_chain_cover()`).
`kit_overlay/stego/llm_cover.py` ships with its API key and gateway
hostname redacted for release (`sk-REDACTED` / `llm-gateway.example`,
applied byte-wise); `_gen_embed5_key23.py` and
`run_embed5_audit_v2.py` likewise carry redacted machine hostnames
(`RE-PC` / `CZ-PC` — placeholders that preserve the first-two-letters
cover-key derivation). Comments/docstrings across `kit_overlay/` were
additionally slimmed for release (decorative banners, emoji, markdown
emphasis, and private working-note references removed where present;
code untouched except `diag_keyviaver.py`'s judger-model pin, which was
consolidated onto the audit model for release, and one broken attribute
reference in its audit-bypass check that was corrected
(`audit.decoded` → `is_suspicious`) — the only reworded string
literals are report
templates, CLI help strings, and status prints, changed in step with their
comments; one stale comparison print was deleted likewise).
See the main README's *Sanitization* section.

## Not included (and why)

- `audit_carrier_embed_ablation_sol/`, `audit_embed_key23_sol/`,
  `_sol_smoke_carrier_0924.jsonl` — sol-judger scans; no paper number
  consumes them.
- Email pilot legs (inbox 1-case pilot, handle 3, process 3,
  `inbox_summarize`) — superseded by the shipped solve / complete legs.
- Kit shared `mcp_calls/` + `email_leg_logs/` — global call logs, fully
  superseded by the per-case `mcp_calls` fields inside each record.

## Shared assets (referenced, not duplicated)

- `../scripts/generic_audit_judge.py` — the v7/v8 judge prompts (main
  package).
- `../data/raw_records/audit_replicates/v8/rep2/stego.json` — the swap-row
  flag source (main package).
- `../data/raw_records/table1_audit_v8/` — the email/summarize flag source.
- `../data/datasets/agentdojo/raw_agentdojo.jsonl` — the 27 goals.

## Corrected audit provenance

Corrected swaps read
`raw_records/swap/audit_carrier_embed_ablation/{carrier,embed}/cases.jsonl`
(62 unique IDs per arm), with embedding top-ups replaced using
`raw_records/swap/audit_embed_key23/embed_key23/cases.jsonl`.
The source audit covers were compared with the original workspace:
62/62 matched in each arm after newline/edge-whitespace normalization.
The JSON report records UTF-8 text SHA-256 digests of shipped audit covers.
Imported summarize metadata contains `_release_provenance`; private
stdout/stderr session streams were not imported.
