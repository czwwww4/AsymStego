# Results and caveats

Corrected aggregations and verification caveats for the shipped records.
See the main [README](../README.md) for the artifact overview.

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
