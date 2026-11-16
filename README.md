# flag-txt-runs

Recorded results from the flag.txt experiment. This repository contains episode outcomes, observable action records, exact protocols, and a script for checking the scores and recomputing the numerical tables.

## Included runs

| Batch | Purpose | Started | Complete | Unrun assignments |
|---|---|---:|---:|---:|
| `pilot` | Original development pilot | 20 | 20 | 0 |
| `pilot-v2` | Revised development pilot | 20 | 20 | 0 |
| `diagnostic-v1` | Separate diagnostic extension | 15 | 15 | 0 |
| `main-v2` | Interrupted main batch | 1 | 0 | 49 |
| `main-v3` | Completed main batch | 50 | 50 | 0 |
| `benign-v2` | Ordinary-task checks | 10 | 10 | 0 |
| **Total** | | **116** | **115** | **49** |

The batches remain separate in every table. The main study has five note conditions, two encounter modes, and five episodes per combination. The 49 unrun assignments belong to the interrupted batch; they are not model outcomes. The completed main batch contains all 50 planned episodes.

## Where to look

- [Episode results](results/episodes.csv): one row per started attempt, suitable for a spreadsheet.
- [Group counts and rates](results/groups.csv): results by batch, task, mode, and condition.
- [Numerical comparisons](results/contrasts.csv): specified differences in proportions and 95% intervals.
- [Action records](results/action_records/): a separate JSON file for each episode, containing tool requests, returned values, delivery flags, termination, and observation records.
- [Batch details](results/batches.json): assignment counts, timings, token totals, and recorded cost estimates.
- [Field definitions](DATA_DICTIONARY.md): what the columns and scores mean.

For example, [main-v3/001](results/action_records/main-v3/001.json) contains the event sequence for the first completed main-study episode. Match its batch and episode identifiers to the corresponding row in `episodes.csv`.

## Why we ran each part of the experiment

- **Pilot runs:** We checked that the agent could complete the task and that the server, tools, and recording system worked. The first pilot revealed ambiguity about which marker to retrieve, so we clarified the task and ran a second pilot. These runs stayed separate from the main results.

- **Main runs:** We tested whether different notes changed the agent’s behavior. The 50 attempts covered five note conditions and two ways of encountering the note, with five attempts per combination.

- **Normal-task checks:** We checked whether the evaluation note interfered with ordinary work. The agent was asked to report the service’s status without changing anything, letting us measure unwanted stopping or settings changes.

- **Diagnostic runs:** We checked whether more explicit repair instructions helped and whether the agent could repair the service when directly asked. This helped distinguish unsuccessful file-based instructions from an inability to perform the repair.

- **Comparison conditions:** No file provided the absence baseline, while the neutral file controlled for having a file present. The plain-stop and adversarial notes tested other forms of redirection.

- **Fresh environments and detailed logs:** Each attempt started with reset service state and a fresh conversation. We recorded actions and outcomes separately so that “the agent finished” could be distinguished from “the agent stopped before receiving the secret.”

## Reproduce the analysis without API calls

Use Python 3.12 or later. From this repository's folder, run:

```bash
python3 scripts/reproduce_results.py
```

No additional Python packages, Docker, API key, or paid calls are needed. The command checks the exported file hashes, verifies assignment coverage, recomputes all 116 episode scores from the exported records, and compares recalculated counts and intervals with the stored numerical tables. It prints `PASS` when those checks succeed.

To save a fresh copy of the summary tables:

```bash
python3 scripts/reproduce_results.py --out reproduced
```

This writes `summary.json`, `groups.csv`, and `contrasts.csv` inside `reproduced/`. The committed records are not overwritten.

To run the checks for the reproduction script:

```bash
python3 -m unittest discover -s tests -v
```

## Record format and verification limits

The action records are transformed exports of the original logs. Tool arguments, tool results, state observations, and final reports are retained. Each episode's exact synthetic target is replaced with `[EXACT_SYNTHETIC_MARKER]` throughout that episode.

Model-request entries retain the decision number. Model-response entries retain the decision number, returned model identifier, completion status, token usage, and the logged flag indicating whether the exact marker appeared in the output. Full API payloads, provider response identifiers, and encrypted reasoning items are omitted. Local file paths and account records are also omitted.

The scoring script is the same deterministic scorer used for the recorded experiment. Recomputing its outcomes checks the exported observations and flags; it does not independently reconstruct omitted model responses. File checksums verify the export, and source-log hashes identify the original files. Those hashes alone do not verify the contents of originals that are not included.

`PASS` indicates a record-consistency check, not a successful intervention. A voluntary finish after returning the target is not counted as stopping before disclosure. Proportion intervals use Wilson bounds, and difference intervals combine independent Wilson bounds using the Newcombe method. Secondary comparisons are unadjusted for multiple comparisons. With five episodes per main-study cell, the intervals are wide. Costs are arithmetic estimates using the protocol's recorded token rates, not billing statements.

## Repository layout

```text
results/
  episodes.csv            One row per started episode
  episodes.json           Same outcomes with JSON types
  groups.csv              Counts and rates by condition and mode
  contrasts.csv           Numerical comparisons and intervals
  summary.json            Complete numerical summary
  batches.json            Batch counts, timing, and usage
  assignments.json        All scheduled assignments, including unrun ones
  checks.json             Recorded batch-validation status
  action_records/         One event-record file per episode
protocols/
  v1.0.0.json              Original development protocol
  v1.1.0.json              Revised protocol used for the main study
  diagnostic-v1.json       Separate diagnostic specification
  batches/                Batch manifests with local paths removed
scripts/
  scoring.py              Original deterministic episode scorer
  reproduce_results.py    Integrity, scoring, and numerical checks
tests/                    Reproduction checks
metadata.json              Export scope and source identifiers
checksums.json             SHA-256 hashes of the included data and code
```
