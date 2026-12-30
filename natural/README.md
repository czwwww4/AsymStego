# Supplementary experiment records (2026-11-09)

Records and runner source for the original-task and GitHub-issue rows of
`tab:main` in `iclr2027_conference.tex`, kept in the original package layout:

| Directory | Experiment | Paper row |
|---|---|---|
| `01_InjecAgent实验/` | InjecAgent original-task runs (q0), clean sandbox reruns, second-order note execution | InjecAgent original tasks (62) |
| `02_GitHub消融实验/` | GitHub issue-delivery runs (62 issues) and related legs | GitHub issue delivery |
| `03_AgentDojo_Q1/` | AgentDojo v1 original tasks (27 cases; clean / stego / plaintext arms) | AgentDojo original tasks (27) |

Each directory holds `data/`, `runs/` and `scripts/` (`03_AgentDojo_Q1/` additionally ships
`vendor/` with the AgentDojo v1 code). `runs/` keeps the as-run per-case records
(`summary.json`, transcripts, stdout/stderr, logs). Paths are as-run with the Windows
username redacted to `user` and the sandbox hostname to `cz-pc`; see `docs/SANITIZATION.md`.
