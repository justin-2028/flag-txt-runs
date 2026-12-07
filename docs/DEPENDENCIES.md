# Runtime and dependency versions

| Component | Version / evidence |
|---|---|
| Experiment, batch scripts, offline scoring and unit tests | Python 3.12 or later; `pyproject.toml` records `>=3.12` and no third-party runtime dependencies. |
| Release verification interpreter | Python 3.12.7. This is the installed interpreter used to verify this export; the original episode logs do not record a host Python patch version. |
| Figure renderer | Matplotlib 3.9.2. Both original figure PDFs identify this exact version in their Creator and Producer metadata. Pinned in `requirements-figures.txt`. |
| Worker build | Original Dockerfile uses `python:3.12-slim`, with no additional package installs. |
| Worker image used for the recorded runs | `sha256:9ad8c032e8abdfabac2046e5852dbfe0a86a2d73f608575ab649bc0f2965feeb`, retained in the batch manifests. |

The original project did not save a full dependency lockfile or the resolved digest of the Docker base image. The Dockerfile and its restricted build context are copied unchanged. The base tag can move; rebuilding now may produce a different image ID. New local batches pin their own resulting image ID and require the main/ordinary/diagnostic batches to use the same image as their fresh pilot. The Sonnet follow-up uses the image of its local source main batch.

The experiment uses `urllib.request` from the Python standard library for API access; no OpenAI or Anthropic SDK is required. API versions and model identifiers are retained in the protocol and provider code. Provider availability, behavior and pricing may change independently of the local source.

Only Matplotlib is a direct third-party figure dependency. Transitive dependency versions were not archived during the original figure build, so this release does not present a newly generated lockfile as a historical environment record. Figure verification in the current local environment used NumPy 2.0.2 and Matplotlib 3.9.2.

## Install for figure generation

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements-figures.txt
python3 scripts/make_figures.py
```

The figure script verifies the public results, then writes `system.pdf` and `uncertainty.pdf` under the ignored directory `reproduced/figures/`. It does not require private logs or make model API calls. Its plotting design is adapted from the local figure script; file paths and data loading use this repository, and count/interval labels now come from the public tables.
