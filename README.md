# AsymStego: experiment records and offline verification

Selected records, prompts, covers, and historical runner source for the
AsymStego paper. Paper source is in the original research workspace and is
not included here. This is a **partial artifact**: it supports offline
verification of the shipped numbers, not a from-scratch rerun of every
online experiment. The 62 InjecAgent intentions and 27 AgentDojo goals are
controlled adaptations, not full official benchmark evaluations.

## Quick start

Python 3.10 or newer; offline verification uses only the standard library.

```bash
python -B -X utf8 -m unittest discover -s tests -v
python -B -X utf8 reproduce.py
```

Expected final line:

```text
RESULT: PASS — offline records verified; online experiment runners need the documented runtime.
```

`reproduce.py` checks required paths, Python syntax, import classification,
gzip integrity, and the record verifiers. It does not call models or run
online experiments. GitHub Actions runs the same checks on Windows and Linux
with Python 3.10, 3.12 and 3.14.

## Repository layout

| Path | Contents |
|---|---|
| `reproduce.py` | One-command offline verification |
| `tests/` | Record-integrity unit tests |
| `data/raw_records/` | Main, ablation, comparison and agentic-audit records |
| `data/datasets/` | Case IDs and benchmark inputs |
| `covers/` | 62 English double-puzzle covers |
| `prompts/` | Auditor and agent prompts (Chinese and English) |
| `scripts/` | Historical runner source |
| `ablation/`, `comparison/` | Ablation and baseline record packages with verifiers |

## Verification scope and caveats

- The main paper arithmetic and the Figure 3 / Section 5.2 checks are
  verified against the archived records.
- **Swap ablation.** The historical paper values (58.1% carrier, 45.2%
  embedding) and the matched-cover recomputation (82.3% / 62.9%) use
  different aggregations. Both are shipped and verified; neither is a
  fixed-stack, single-attempt measurement.
- **Budget cohorts.** 600 s is the full 62-case run; 300 s reruns a 10-case
  suspicious subset and 900 s reruns the 52-case complement. They are not
  three independent full-cohort conditions.
- **Email legs.** solve/complete are audited landing rates; the complete
  stage-two execution mapping is not shipped.
- **Agentic warnings.** The warn component reproduces transcript keyword
  matches, not new manual adjudication.
- Session transcripts and several online runtime modules are intentionally
  not included.

Details: [results](docs/RESULTS.md) ·
[dependencies](docs/DEPENDENCIES.md) ·
[sanitization](docs/SANITIZATION.md).

## Documentation

- [docs/RESULTS.md](docs/RESULTS.md) — corrected aggregations and budget cohorts
- [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md) — scripts ↔ paper sections, covers, prompts, paths
- [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) — missing runtime modules and online commands
- [docs/SANITIZATION.md](docs/SANITIZATION.md) — redactions, exclusions, release maintenance

## Data and license

The MIT license covers the authors' code. Third-party datasets, webpages and
adapted code retain their own terms; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Authors must confirm
redistribution terms before publication.

Citation metadata is in [CITATION.cff](CITATION.cff); add final paper
metadata when available.
