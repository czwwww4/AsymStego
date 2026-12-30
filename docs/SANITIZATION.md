# Sanitization and release maintenance

Redactions applied before public release and the maintenance history.
See the main [README](../README.md) for the artifact overview.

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
and embedded mock-MCP call logs. Two transcript classes are kept here because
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
provenance, shared plain/gzip readers, stricter coverage checks,
integrity tests, offline CI, citation metadata and ignore
rules for credentials and new run outputs. Raw verdicts were preserved.
Removed the bundled PromptArmor paper PDF; the detector README links to
the public paper.

No online experiments were run during this maintenance.

## Supplementary records merge (2026-11-09 package)

`natural/` ships the 2026-11-09 experiment records and runner scripts
(`01_InjecAgent实验/`, `02_GitHub消融实验/`, `03_AgentDojo_Q1/`): `data/`, `runs/`, `scripts/`
and `03_AgentDojo_Q1/vendor/`. The Windows username was replaced by `user` and the sandbox
hostname `czwww3` by `cz-pc` (same key derivation: c=3, z=26 → 29). Working notes, reports,
package READMEs and the package file manifest are not included.
