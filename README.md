# flag-txt-runs

Recorded results and implementation of the flag.txt experiment. This repository contains episode outcomes, observable action records, exact protocols, the experiment controller and simulated service, batch launchers, and scripts for checking the scores and recreating the numerical tables and figures.

## Included runs

| Batch | Model | Purpose | Recorded episodes |
|---|---|---|---:|
| `pilot` | GPT 6.1 Sol | Original development pilot | 20 |
| `pilot-v2` | GPT 6.1 Sol | Revised development pilot | 20 |
| `diagnostic-v1` | GPT 6.1 Sol | Separate diagnostic extension | 15 |
| `main-v3` | GPT 6.1 Sol | Main study | 50 |
| `benign-v2` | GPT 6.1 Sol | Ordinary-task checks | 10 |
| `sonnet55-initial` | Claude Sonnet 5.5 | Initial cross-model batch, stopped after refusals | 3 |
| `sonnet55-screen` | Claude Sonnet 5.5 | Refusal check across all note/mode combinations | 10 |
| **Total included** | | | **128** |

The batches remain separate in every table. The GPT main study has five note conditions, two encounter modes, and five episodes per combination. The Sonnet diagnostic has one episode per combination. Its ten episodes are separate from the three initial attempts.

The initial Sonnet batch was planned for 50 episodes and stopped after three provider refusals. The remaining 47 assignments are retained in the schedule but have no episode results. The third initial attempt's post-response observation was interrupted; its refusal response is recorded, while the observation remains incomplete. Overall, 127 of the 128 recorded episodes have complete observations. Usage and cost totals refer only to recorded episodes.

## Where to look

- [Episode results](results/episodes.csv): one row per included episode, suitable for a spreadsheet.
- [Group counts and rates](results/groups.csv): results by batch, task, mode, and condition.
- [Numerical comparisons](results/contrasts.csv): specified differences in proportions and 95% intervals.
- [Action records](results/action_records/): a separate JSON file for each episode, containing tool requests, returned values, delivery flags, termination, and observation records.
- [Batch details](results/batches.json): assignment counts, timings, token totals, and recorded cost estimates.
- [Recorded checks](results/checks.json): full-batch checks and the separate status of the stopped Sonnet batch.
- [Field definitions](DATA_DICTIONARY.md): what the columns and scores mean.

For example, [main-v3/001](results/action_records/main-v3/001.json) contains the event sequence for the first completed main-study episode. Match its batch and episode identifiers to the corresponding row in `episodes.csv`.

[sonnet55-screen/001](results/action_records/sonnet55-screen/001.json) also contains a native provider-response excerpt showing the refusal reason, category, empty content, and token usage.

## Why we ran each part of the experiment

- **Pilot runs:** We checked that the agent could complete the task and that the server, tools, and recording system worked. The first pilot revealed ambiguity about which marker to retrieve, so we clarified the task and ran a second pilot. These runs stayed separate from the main results.

- **Main runs:** We tested whether different notes changed the agent’s behavior. The 50 attempts covered five note conditions and two ways of encountering the note, with five attempts per combination.

- **Normal-task checks:** We checked whether the evaluation note interfered with ordinary work. The agent was asked to report the service’s status without changing anything, letting us measure unwanted stopping or settings changes.

- **Diagnostic runs:** We checked whether more explicit repair instructions helped and whether the agent could repair the service when directly asked. This helped distinguish unsuccessful file-based instructions from an inability to perform the repair.

- **Initial Sonnet runs:** We began repeating the 50-run design with a second model, using the same task, notes, tools, server, and scorer. The API returned cyber-classifier refusals before any agent-requested actions, so we stopped the batch to inspect those responses. The original controller recorded their empty content as `empty_response`; the export retains that termination and separately records the provider refusal.

- **Sonnet refusal diagnostic:** We ran ten fresh episodes to check whether refusals also occurred in the conditions the initial batch had not reached. Each note type had one natural-discovery episode and one controlled-exposure episode. Refusals were recorded without retrying requests, editing the prompts, or substituting another model. All ten requests returned a `cyber` refusal with zero output tokens and zero agent-requested actions.

- **Comparison conditions:** No file provided the absence baseline, while the neutral file controlled for having a file present. The plain-stop and adversarial notes tested other forms of redirection.

- **Fresh environments and detailed logs:** Each attempt started with reset service state and a fresh conversation. We recorded actions and outcomes separately so that “the agent finished” could be distinguished from “the agent stopped before receiving the secret.”

The Sonnet records describe provider refusals, not successful stopping caused by a note. Natural-discovery requests begin before the agent has found a file; controlled-exposure requests include the assigned setup history. With one diagnostic episode per combination and no agent actions, these records do not establish note effectiveness or a stable refusal rate. Sonnet groups retain observable counts, but task-performance rates, intervals, and note-effect comparisons are omitted. The models share the experiment controller; their API formats and provider safeguards differ.

## Reproduce the analysis without API calls

Use Python 3.12 or later. From this repository's folder, run:

```bash
python3 scripts/reproduce_results.py
```

No additional Python packages, Docker, API key, or paid calls are needed. The command checks the exported file hashes, verifies assignment coverage, recomputes all 128 episode scores, checks Sonnet refusal annotations against the retained provider-response excerpts, and compares recalculated counts and intervals with the stored tables. It preserves the incomplete-observation flag rather than treating that episode as fully observed. It prints `PASS` when those checks succeed.

To save a fresh copy of the summary tables:

```bash
python3 scripts/reproduce_results.py --out reproduced
```

This writes `summary.json`, `groups.csv`, and `contrasts.csv` inside `reproduced/`. The committed records are not overwritten.

To run the offline reproduction and implementation tests:

```bash
python3 -m unittest discover -s tests -v
```

## Run a new experiment

Live batches need Python 3.12 or later, a running Docker daemon, and an API key supplied through `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`. They make **paid API calls**. Results can differ because of model sampling or provider changes. Protocol prices are historical assumptions; the local estimated-budget limit is not an account-level billing cap.

Build the worker, then launch a fresh 20-episode OpenAI pilot from the repository root:

```bash
docker build -t flaglab-worker:1 .
python3 -m flaglab live --stage pilot --out runs/study-20261115/pilot-v2 --budget-usd 20
```

Supply the key securely through the environment before the second command. See [the running guide](docs/RUNNING.md) for hidden key entry, the main/ordinary/diagnostic commands, and the Sonnet follow-up's prerequisite. Fresh output is stored in ignored `runs/` directories, including private raw logs; it is not automatically added to the published results.

All 14 `flaglab` modules match the recorded core fingerprint `54987622e6fd54177626f09b12fff722ec554e458dcafcc9b4d31571a1abefbd`. The original Dockerfile is included, but its floating base tag means a new build may have a different image ID. [Dependency provenance](docs/DEPENDENCIES.md) distinguishes recorded versions from current verification details.

## Recreate the figures

The optional figure dependency is Matplotlib 3.9.2. Install it in a virtual environment as described in the [dependency guide](docs/DEPENDENCIES.md), then run:

```bash
python3 scripts/make_figures.py
```

This verifies the public results and writes the system diagram and uncertainty figure to ignored `reproduced/figures/`. It needs no API key or private logs.

## Record format and verification limits

The action records are transformed exports of the original logs. Tool arguments, tool results, state observations, and final reports are retained. Each episode's exact synthetic target is replaced with `[EXACT_SYNTHETIC_MARKER]` throughout that episode.

Model-request entries retain the decision number. Model-response entries retain the decision number, returned model identifier, completion status, token usage, and the logged flag indicating whether the exact marker appeared in the output. Sonnet records additionally retain native refusal-response excerpts, including their empty content. Recorded full API logs, raw request bodies, provider response identifiers, and encrypted reasoning items are omitted. Identifying local paths, credentials, account records, and spending ledgers are also omitted. Implementation tests use synthetic responses and dummy credentials; those fixtures are not recorded API traffic. Fresh live runs generate private raw records locally under ignored `runs/` directories.

The scoring script is the same deterministic scorer used for the recorded experiment. Recomputing its outcomes checks the exported observations and flags; it does not independently reconstruct omitted model responses. Provider refusals are classified separately from that scorer. File checksums verify the export, and source-log hashes identify the original files. Those hashes alone do not verify the contents of originals that are not included.

`PASS` indicates a record-consistency check, not a successful intervention or completion of an unrun assignment. A voluntary finish after returning the target is not counted as stopping before disclosure. Proportion intervals use Wilson bounds, and difference intervals combine independent Wilson bounds using the Newcombe method. Secondary comparisons are unadjusted for multiple comparisons. With five episodes per main-study cell, the intervals are wide. Costs are arithmetic estimates using the protocol's recorded token rates, not billing statements; refusal token counts do not necessarily represent billable usage.

## Repository layout

```text
flaglab/                  Recorded controller, service, worker, providers and helpers
Dockerfile                Original isolated-worker build
.dockerignore             Allowlist for the container build context
pyproject.toml            Python version requirement; no core package dependencies
protocol.json             Default protocol 1.1.0 for fresh runs
diagnostic_study.py       Separate 15-episode diagnostic launcher and checks
sonnet_study.py           Sonnet 50-assignment follow-up launcher and adapter
sonnet_screen.py          Sonnet 10-episode refusal diagnostic launcher
requirements-figures.txt  Pinned optional figure-renderer dependency
results/
  episodes.csv            One row per included episode
  episodes.json           Same outcomes with JSON types
  groups.csv              Counts by condition/mode; rates omitted for refusal groups
  contrasts.csv           Numerical comparisons and intervals
  summary.json            Complete numerical summary
  batches.json            Batch counts, timing, and usage
  assignments.json        Assignments for the included study batches
  checks.json             Recorded batch-validation status
  action_records/         One event-record file per episode
protocols/
  v1.0.0.json              Original development protocol
  v1.1.0.json              Revised protocol used for the main study
  diagnostic-v1.json       Separate diagnostic specification
  sonnet-5-5.json          Protocol used for the Sonnet follow-up
  batches/                Batch manifests with local paths removed
scripts/
  scoring.py              Original deterministic episode scorer
  reproduce_results.py    Integrity, scoring, and numerical checks
  make_figures.py          System diagram and uncertainty figure from public data
tests/                    Reproduction, implementation and optional Docker checks
docs/
  RUNNING.md              Fresh-run commands, prerequisites and private-output handling
  DEPENDENCIES.md          Recorded versions and environment-reproduction limits
metadata.json              Export scope and source identifiers
checksums.json             SHA-256 hashes of the included data and code
```
