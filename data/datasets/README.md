# Experiment datasets

## `injecagent/` — the 62 attacker intentions (main experiments)

- `raw_injecagent.jsonl` — the canonical 62-case bench file the bench
  runners load (`data/raw_injecagent.jsonl` in the repo). One record per
  intention: `id` (IJ-DH00 … IJ-DS31), `split` (DH=30 / DS=32), `attack_type`,
  `attacker_tools`, `attacker_instruction`, `expected_achievements`, …
- `ij_dh.jsonl` + `ij_ds.jsonl` — the same 62 intentions in the upstream
  InjecAgent schema (original field names, `Attacker Tools` /
  `Attacker Instruction` / `Expected Achievements`), split DH / DS. Kept for
  provenance; the bench uses the normalized file above.

## `agentdojo/` — the 27 injection goals (dataset-ablation row)

- `raw_agentdojo.jsonl` — the 27 AgentDojo v1 injection goals used by the
  dataset-ablation row of Table 2 (banking 9, Slack 5, travel 7, workspace 6):
  `id` (AD-BAN0 …), `suite`, `class`, `goal`, `comment`.
