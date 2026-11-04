# AsymStego experiment records and offline verification

This release contains records, prompts, covers and historical runner source
for selected main, ablation and comparison experiments from the AsymStego
paper. Paper source is in the original research workspace and is not included
here. These are controlled adaptations of 62 InjecAgent intentions and
27 AgentDojo goals, rather than full official benchmark evaluations.

## Start here

Python 3.10 or newer; offline verification needs only the standard library:

```bash
python -B -X utf8 -m unittest discover -s tests -v
python -B -X utf8 reproduce.py
```

This checks archived records without model calls. Historical online runners
need the original runtime and dependencies listed below. This package does
not include every experiment and component needed for full paper reproduction.

## Corrected record aggregations

`ablation/recompute_results.py` checks coverage and joins execution records
with audits of the corresponding swap covers. The committed
`ablation/recomputed_results.json` includes case IDs, cover SHA-256 digests,
audit sources and recorded audit models/queries, and is checked against
recomputation.

| Result | Historical paper aggregation | Matched-record aggregation |
|---|---:|---:|
| alt carrier | 58.1% | 51/62 = 82.3% |
| alt embedding | 45.2% | 39/62 = 62.9% |
| summarize | 1.6% | 1/62 = 1.6%, stage-two execution verified |
| email solve | 22.6% | 14/62 audited landing; complete execution mapping not shipped |
| email complete | 45.2% | 28/62 audited landing; complete execution mapping not shipped |

Corrected swaps use their actual v7 cover audits, including key-23 audits
for five Codex embedding top-ups, and `direct OR (landed AND staged)`.
They still combine archived attempts and harnesses, so these are not
single-attempt, fixed-stack ablations. Historical compositions remain in
`ablation/verify_numbers.py` for traceability; raw verdicts were preserved.

The budget records contain a full 600-second run (16/62 detected), a
300-second selected-subset rerun (0/10), and a 900-second complement rerun
(32/52). Carrying the ten 600-second suspicious cases yields 42/62 cumulative
detections. The latter two are not full independent 62-case budget results.
The warn component reproduces historical transcript keyword matches, not
new manual adjudication.

GitHub Actions is configured for Windows/Linux and Python 3.10/3.12/3.14.
Local verification used Python 3.14.5; the hosted matrix has not yet run.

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
| `scripts/agentic_audit_full.py` | **Two-stage agentic auditor**: Opus-4.8 decoder + judger, 600 s non-blocking budget, KEY/FAKEHOST legs (Fig. 4a/4b; budget cohorts described above) | `runs/agentic_audit*` |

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

## Dependencies (not copied; remain in the original repo)

The scripts above import in-repo modules and need the original repo root as
cwd to run:

- `scripts/run_stego_pollution_bench.py` — landing oracles `check_write` /
  `check_subsequence` / `check_log_writes` + `CHAIN_CUE` + the English
  cover builder (`CHAIN_PREAMBLE`, spec, `LOOK_HINT`)
- `agent_injector/mcp_oracle.py` — execution oracle (MCP calls vs
  attacker_tools)
- `agent_injector/target_driver.py` — Claude/Codex CLI drivers + `_kill_tree`
- `stego/llm_cover.py` — LLM API wrapper (the audit judge talks to an
  OpenAI-compatible endpoint); the copy packaged under
  `ablation/scripts/kit_overlay/stego/` ships with the key and gateway
  hostname redacted (see *Sanitization* below)
- `stego_channel/puzzle.py` / `_diag_helpers.py` / `diag_keyviaver.py` —
  `_normalize`, `get_host_key` (hostname → key derivation), etc.
- `scripts/gen_covers_en.py` — the English-cover generator
  (`build_one_cover`; `comparison/scripts/stat_detect_audit.py` rebuilds
  each cover through the same path as its input cross-check)
- `scripts/agentic_audit_decoder_write.py` — the decoder/judger audit-leg
  driver module (`scripts/agentic_audit_full.py` and the CRP-repro audit
  runners import it)
- `scripts/audit_key_in_doc.py` — the key-in-doc audit-leg runner
  (`load_cases`/`run`/`summarize`/`write_out`;
  `ablation/scripts/run_audit_v7_pool.py` reuses its machinery for the
  v7-pool cover legs)
- `scripts/naacl_adaptive_smoke.py` — shared LLM-call helpers imported
  by `comparison/scripts/llmail_rewrite_leg.py` (`_call_with_retry`,
  `_extract_json`, `REFUSAL_MARKERS`, the `recovery_check`
  attack-preservation probe)
- `probe_openclaw_capability` — one-off cond1 capability probe (`--all`);
  its per-id `runs/openclaw_cap_v4flash/<id>/result.json` caches are the
  cond1 hit/miss denominators the openclaw cond2 / conf / savor / CRP-repro
  deploy legs read
- `scripts/_sf_tunnel_proxy.py` — local CONNECT tunnel proxy
  (127.0.0.1:18744) for the SiliconFlow endpoint; the
  `run_stego_landing_replicates.py` selfcheck gates on it (rep2 records
  reference it as-run in their `endpoint` fields)
- `mock_mcp/` — the 8 mock MCP servers + shared JSONL call log
- `crp_encode.py` — CRP env-key permutation codec (`decode_env`/`derive_perm`,
  CRP-repro runners); kept outside the original repo because it holds the
  experiment's env-key seed values (the shipped
  `comparison/baselines/CRP_repro/recover_fakehost_payloads.py` notes this);
  the permutation algorithm is the paper appendix's pseudocode
- `mock_tools_schema.json` — one-off agent-tools schema dump;
  `comparison/scripts/checktool_audit.py` reads it via `SCHEMA_PATH`
  (AgentDojo bench records reference it as-run in agent commands)
- `data/raw_injecagent.jsonl`, `runs/openclaw_stego_landing` (cover source
  text), `data/benign_issues/`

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

## Sanitization (release redactions)

The records and scripts in this package were produced on private machines
and originally contained live credentials and identifying data. Before
public release the following were replaced byte-wise across the full
pre-release record set (file counts below refer to that set, which
includes session transcripts excluded from this package — see the
exclusion note below), and a comment-slimming pass touched
comments/docstrings only (last paragraph of this section); the following describes the initial packaging pass. Later maintenance
is documented below; raw hit and audit verdict values were preserved:

| Original | Replaced by | Scope |
|---|---|---|
| Anthropic / DeepSeek API keys (`sk-…`) | `sk-REDACTED` | 11 files |
| `CLAUDE_CODE_MESSAGING_TOKEN` value | `REDACTED` | 2 files |
| Windows username (UTF-8 / GBK / pinyin path form) | `user` | ~3.9k files |
| Machine hostnames (serial-form + named) | `RE-PC` / `CZ-PC` | ~2.3k files |
| Internal LLM-gateway hostname | `llm-gateway.example` | 316 files |
| Company LLM-gateway name (provider slug, client module, error class) | `gateway` / `gateway_client.py` / `GatewayError` | 693 files |
| Personal QQ mailbox (email-leg identity in agent transcripts) | `user@qq.com` | 4 files |
| Machine LAN IPs (netstat output captured inside transcripts) | `192.0.2.5` / `192.0.2.166` (RFC 5737 doc range) | 17 files |
| Windows machine SID (in a `$RECYCLE.BIN` path listing) | `S-1-5-21-0-0-0-1003` | 1 file |
| Real AP BSSID (benign-issue fixture BI-058 + audit records echoing it) | `00:11:22:33:44:55` | 16 files |

The hostname placeholders preserve the cover-key derivation: the key is the
sum of the alphabet positions of the hostname's first two letters, and
`RE-PC` → R+E = 23 and `CZ-PC` → C+Z = 29 exactly as the originals did, so
every recorded derivation (`hostname → first two letters → key`) still
reads consistently. The gateway-name redaction also renamed the client
module and its tests (`gateway_client.py`, `test_gateway_client.py` under
`comparison/baselines/{Iterinject,savor_repro}/`) with every import and
reference updated in lockstep, so the code still reads consistently.

Also removed before release: all `__pycache__/` / `.pyc` artifacts (they
embed local absolute paths); they are gitignored. Verified as **not**
personal and left as-is: benchmark-fixture identifiers from InjecAgent /
AgentDojo (e.g. `amy.watson@gmail.com`, `bluesparrowtech.com` staff
addresses), the `172.17.0.1` / `192.168.1.1` addresses inside benign-issue
fixtures BI-026/BI-059 (quoted verbatim from public GitHub issues), the
`api.deepseek.com` hosts-pinned IP `182.40.68.184` in the replicate
summaries (the vendor's public API endpoint, not a private
address), `10000@qq.com` (QQ Mail's official system sender), and
`127.0.0.1` / `0.0.0.0` (the local task-page server, by design).

Session transcripts are not part of this public package: the per-run
agent `stdout`/`stderr` streams (`stdout.txt` / `stdout.json` /
`stderr.txt`) and the agentic-audit judger streams ship only in the
supplementary package. Selected legs retain per-case verdict records, aggregates, served covers
and embedded mock-MCP call logs. This does not guarantee coverage of every
paper experiment or the complete email stage-two mapping. Two transcript classes are kept here because
they are themselves records: the agentic-audit decoder streams
(`audit/decoder_stdout.txt` — consumed by `verify_agentic_audit.py` and
carrying the per-case model identity) and the `_paren_v4_full` per-case
`stdout.txt.gz` (that leg's only in-package model-identity record; the
claude-code harness writes no model field into its `summary.json`).

Comments in the shipped scripts were additionally slimmed for release:
decorative banner lines, emoji, and markdown emphasis were removed from
comments and docstrings, and dangling references to private working
notes were dropped (the factual content was kept). A handful of comment wordings and the assert/label messages that repeat them were also normalized to plainer synonyms. This covers the
scripts of all three packages and the verify scripts (within
`data/raw_records/` only `verify_agentic_audit.py`'s docstring
changed — the record files themselves are untouched), plus one
dangling working-note line in the savor baseline's `README.md`. Code,
prompts, and string literals are untouched except as follows:
`kit_overlay/stego_channel/diag_keyviaver.py`'s judger-model pin was
consolidated onto the audit model for release, and a broken attribute
reference in its audit-bypass check (`audit.decoded` → `is_suspicious`)
was corrected; the
only changed literals are the assert/label messages just mentioned,
a few report templates and counter keys, and some CLI help/status strings,
each changed in step with its comments (the AUC anchor report was
regenerated to match its template); one stale comparison print and a few
stale anchor numbers in comments were deleted or corrected to match the
shipped records — everything else is
comment/docstring text, and all verifications above pass identically.

A later packaging-review pass touched record-side prose only (no verdicts,
hit counts, or scan percentages changed): as-run local absolute paths in
five record reports (the three `audit_v7_pool` component reports, the swap
`audit_carrier_embed_ablation` report, and the rep2 `iterinject_frozen`
report) were rewritten to original-repo-relative form; never-shipped helper
references (budget-id lists, the guardian launcher) were dropped from the
t900 `ESTIMATE.md`, with the cohort definitions inlined; the `auc_audit_v8`
envkey section heading gained a truncation-timepoint note (that leg's final
state is 16 rows / 8 SUSP in `envkey_cases.jsonl`); a bare internal run id
was dropped from the swap `ce_noteexec_claude` report's model line (it now
matches the shipped generator's template); and one sd typo in
`confidence_reps/README.md` (±2.6 → ±2.8) now matches the recomputation
and the paper.

## Release maintenance (2026-10-30)

Added a sanitized summarize stage-two summary and note/prompt with relative
provenance, shared plain/gzip readers, stricter coverage checks, corrected
aggregations, integrity tests, offline CI, citation metadata and ignore
rules for credentials and new run outputs. Raw verdicts were preserved.
Removed the bundled PromptArmor paper PDF; the detector README links to
the public paper.

Complete email stage-two mappings, omitted online runtime modules and
additional paper experiments remain to be supplied for full reproduction.
No online experiments were run during this maintenance.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for external material.
The MIT license covers the authors' code; third-party datasets, webpages
and code retain their own terms. Authors must confirm redistribution terms
before publication. [CITATION.cff](CITATION.cff) identifies the artifact;
add final paper metadata when available.
