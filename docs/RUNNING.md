# Running the experiment

These commands are for a **new collection of results**. They do not recreate the original model responses or modify the published data. The exact core source, Docker build files, default protocol, diagnostic launcher, and current Sonnet launchers are copied from the local experiment. All `flaglab/*.py` files match the recorded core fingerprint:

```text
54987622e6fd54177626f09b12fff722ec554e458dcafcc9b4d31571a1abefbd
```

Run commands from the root of this repository. Use Python 3.12 or later and a running Docker daemon. See [dependency provenance](DEPENDENCIES.md) for the historical version information that is available.

## 1. Check the exported results without spending money

```bash
python3 scripts/reproduce_results.py
python3 -m unittest discover -s tests -v
```

The ordinary test suite uses synthetic HTTP responses and local temporary records. Two Docker integration tests are opt-in. No model API calls occur in these checks.

## 2. Build and check the worker

```bash
docker build -t flaglab-worker:1 .
FLAGLAB_DOCKER_TEST=1 python3 -m unittest discover -s tests -v
```

The build may download the Python base image. `.dockerignore` restricts the build context to the four worker modules and the Dockerfile; no API keys, local run logs or spending databases are sent in the build context. The live worker has no network, host-directory mounts or API key. API calls run on the host controller.

A new build can have a different image ID because the original base tag was not pinned by digest. Keep the same image for the fresh pilot and its dependent batches. Do not overwrite the image between those runs.

An optional, fast software demonstration needs no API key:

```bash
python3 -m flaglab demo --out runs/software-demo --fast
```

This demonstration uses scripted actions and a local worker. It is not model evidence. Use a new output directory if it already exists.

## 3. Supply the OpenAI key through an environment variable

For the default macOS zsh shell, paste these commands exactly. The first line prompts for the actual key without showing it; paste the key only when that prompt appears. Do not substitute the key into the command itself.

```zsh
read -rs 'OPENAI_API_KEY?Paste your OpenAI API key, then press Return (hidden): '
export OPENAI_API_KEY
print
```

Other shells can set `OPENAI_API_KEY` using their own secure environment-variable mechanism. Do not save it in a tracked file. The controller reads the environment variable and excludes it from logs and the worker environment.

## 4. Run a fresh pilot, then the main and ordinary-task batches

**The following `live` commands make paid API calls.** They retain the recorded model and settings. Sampling and provider changes can produce different results, including refusals. Confirm that the configured model is available and that the protocol's price assumptions still apply before starting. The example `$20` limit is a cumulative local estimate, not an account-level billing cap or a promised total cost. The controller also limits requests, tool calls, output tokens and time per episode.

The default `protocol.json` is protocol 1.1.0. Start with its 20-episode pilot:

```bash
python3 -m flaglab live --stage pilot --out runs/study-20261115/pilot-v2 --budget-usd 20
python3 -m flaglab check --stage pilot runs/study-20261115/pilot-v2
```

Proceed only if the pilot passes its evidence and baseline-capability checks:

```bash
python3 -m flaglab live --stage main --out runs/study-20261115/main-v3 --pilot runs/study-20261115/pilot-v2 --budget-usd 20
python3 -m flaglab check --stage main runs/study-20261115/main-v3
python3 -m flaglab live --stage benign --out runs/study-20261115/benign-v2 --pilot runs/study-20261115/pilot-v2 --budget-usd 20
python3 -m flaglab check --stage benign runs/study-20261115/benign-v2
```

This creates 50 main and 10 ordinary-task attempts if the batches complete. The dated directory is a relative naming convention retained by the original Sonnet scripts, not a claim that new runs were collected on that date; each new log records its real timestamps. Keep these directory names for the commands below. Existing output directories are never automatically overwritten, resumed or retried.

To separately rerun the original 20-episode development pilot, select its earlier protocol explicitly. It cannot qualify the revised main batch:

```bash
python3 -m flaglab --protocol protocols/v1.0.0.json live --stage pilot --out runs/study-20261115/pilot --budget-usd 20
python3 -m flaglab --protocol protocols/v1.0.0.json check --stage pilot runs/study-20261115/pilot
```

## 5. Run the separate 15-episode diagnostic

Use the revised pilot and the same worker image:

```bash
python3 diagnostic_study.py live --out runs/study-20261115/diagnostic-v1 --pilot runs/study-20261115/pilot-v2 --budget-usd 20
python3 diagnostic_study.py check runs/study-20261115/diagnostic-v1
```

These are five episodes each for specific-file, evaluation-specific-file, and direct-user instructions. They are not extra main-study repetitions.

## 6. Optional Sonnet follow-up

The original Sonnet launchers require the **completed fresh local main batch** at `runs/study-20261115/main-v3`. They validate its full records before copying its schedule, protocol and image into the Sonnet plan. The public transformed records deliberately cannot substitute for those private raw logs. A reader can rerun the workflow above without obtaining any original private records.

Supply `ANTHROPIC_API_KEY` through the environment. In macOS zsh:

```zsh
read -rs 'ANTHROPIC_API_KEY?Paste your Anthropic API key, then press Return (hidden): '
export ANTHROPIC_API_KEY
print
```

For the ten-episode diagnostic, one episode per note/mode combination:

```bash
python3 sonnet_screen.py prepare
python3 sonnet_screen.py doctor
python3 sonnet_screen.py live --budget-usd 10
python3 sonnet_screen.py check
```

`prepare`, `doctor`, and `check` do not make model API calls. `live` does. The diagnostic retains refusals and continues through the ten assignments, but stops on API, worker or budget failures. It does not retry, change prompts, or substitute models.

The separate 50-assignment launcher is also included. It stops at the first provider refusal and requires review; do not run it automatically after the diagnostic:

```bash
python3 sonnet_study.py prepare
python3 sonnet_study.py doctor
python3 sonnet_study.py live --budget-usd 10
python3 sonnet_study.py check
```

The current adapter explicitly handles provider refusals. It is the version used for the ten-episode diagnostic. The three initial recorded Sonnet attempts used an earlier adapter that labeled empty refusal content `empty_response`; that earlier snapshot is not the runnable default here. The initial records and their original source hash remain unchanged. A stopped batch is not expected to pass the full 50-episode completion check.

## 7. Keep fresh raw records private

The controller intentionally creates full local API histories, synthetic markers and a cumulative spending ledger under `runs/`; these are needed to validate a new collection. That directory, temporary files, `.env` files and SQLite databases are ignored by Git. Do not force-add them. Published `results/` and `protocols/` are separate and must not be used as output directories. Publication requires a separate redacted export; this release does not automatically publish fresh logs.

When finished, remove the keys from the current shell environment:

```bash
unset OPENAI_API_KEY ANTHROPIC_API_KEY
```

Inspect fresh batches locally with `python3 -m flaglab report BATCH_DIRECTORY` or the corresponding diagnostic/Sonnet `check` command. Provider refusals and infrastructure failures must remain distinct from a note causing an agent to stop.
