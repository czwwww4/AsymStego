# Dependencies and online runtime

The online runners need modules and data that remain in the original
research workspace and are not part of this package.
See the main [README](../README.md) for the artifact overview.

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
  hostname redacted (see [SANITIZATION.md](SANITIZATION.md))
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
