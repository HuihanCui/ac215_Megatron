# HealthOps
Harvard APCOMP215 Course Project

## Milestone 2 deliverables, where to find each one

| Deliverable (course page) | Where it is in this repository |
|---|---|
| 1. Screenshot of running instances | [docs/screenshots/](docs/screenshots/README.md): local Compose stack, `make rag` run, API docs page, data pipeline `make run` |
| 1. Setup documentation | "Quick start" and "Reproducing this project" below; [data/README.md](data/README.md); [src/frontend-app/HealthOpsUploader/README.md](src/frontend-app/HealthOpsUploader/README.md) |
| 2. Dockerfiles and build instructions | `src/<service>/Dockerfile` for api-service, synthea-generator, data-collector, data-processor, data-synthesizer; build through [docker-compose.yml](docker-compose.yml) |
| 2. `pyproject.toml` (uv) per container | `src/<service>/pyproject.toml` + `uv.lock` in each of the five service folders |
| 2. Compose and one-command run | [docker-compose.yml](docker-compose.yml), [Makefile](Makefile): `make all` (first-time setup, all three pipelines in order); one command per pipeline: `make run` (data), `make rag` (RAG ingest), `make app` (application). See "Running the system" below |
| 2. Pipeline documentation and exact run instructions | "Data pipeline and versioning" below, [data/README.md](data/README.md), the README in each `src/<service>/` |
| 2. Data/version tracking | DVC pointers and manifests under [data/](data/README.md) (`raw-v1`, `canonical-v0.1`, `synthetic-v0.1`); every container logs its input and output versions |
| 2. Evidence the pipeline works end to end (logs + sample input → output) | [docs/evidence/](docs/evidence/README.md): one row per container with its run log and a sample input → output artifact (API upload, replay and the three tools; RAG ingest; container test suite; data pipeline run logs and one synthetic user's rows from true daily state to device observations) |
| 3. Containerized RAG pipeline (chunking, vectorization, DB) | `rag-ingest` service in [docker-compose.yml](docker-compose.yml); code in [src/api-service/healthops/knowledge/](src/api-service/healthops/knowledge/); scripts in `src/api-service/scripts/knowledge/`; corpus manifest in [knowledge/](knowledge/README.md); migration `0004_reference_chunks` (pgvector) |
| 3. RAG design and usage documentation | "Reference library (RAG)" below; [knowledge/README.md](knowledge/README.md); [docs/api-contract.md](docs/api-contract.md) (tool and card contract) |
| 3. Logs of RAG pipeline runs | [src/api-service/examples/rag-ingest-run.log](src/api-service/examples/rag-ingest-run.log) |
| 3. One end-to-end retrieval example | [docs/rag-retrieval-example.md](docs/rag-retrieval-example.md) (readable) and [src/api-service/examples/reference-lookup.synthetic.json](src/api-service/examples/reference-lookup.synthetic.json) (raw API response); evaluation in [src/api-service/eval/RESULTS.md](src/api-service/eval/RESULTS.md) |
| 5. Application mock-up / wireframe | [docs/app-mockup/wireframe.svg](docs/app-mockup/wireframe.svg) |
| 5. Minimal working app skeleton (UI + back end) | [docs/app-mockup/README.md](docs/app-mockup/README.md): Simulator screenshots of the three tabs against the local API, and the changes since the Milestone 1 design; code in [src/frontend-app/](src/frontend-app/README.md) and [src/api-service/](src/api-service/README.md) |
| Tests and checks | "Tests and checks" below (host suite, Docker suite, Swift, repository policy) |

## Current status (2026-10-19)

A single-tester development system, verified end to end on a physical iPhone against a
single-GPU cloud VM. It is not a publicly deployable or multi-user health platform.

- **Server** (`src/api-service/`): FastAPI + PostgreSQL ingestion with replay-safe
  deduplication and conflict detection; three deterministic, user-scoped history tools
  (`availability`, `daily-summary`, `period-comparison`) that never fill missing data with zero
  and refuse requests above explicit limits (93-day windows, 10000 records) instead of
  truncating; a single-turn assistant (`POST /v1/assistant/ask`) in which a local open-weight
  model may only call those tools, the server resolves dates and injects identity, and the
  model never writes numbers: Python builds data cards, the model cites them in three finding
  types, the server verifies each finding and renders fixed templates (unverifiable
  explanations degrade to a fixed fallback; refusals are fixed sentences by category); a
  server-side **Google Health connector** (OAuth on the server, encrypted refresh tokens,
  user-triggered sync of Fitbit steps, resting heart rate, HRV RMSSD and sleep; continuous
  heart rate is not synced; Apple Health copies inside Google Health are skipped).
- **iOS** (`src/frontend-app/HealthOpsUploader/`): HealthKit upload with consent and replay-safe
  incremental sync; an Overview tab with one deterministic chart per metric and separate
  Apple Health / Google Health lines; an Ask tab that decodes only display fields and treats
  unknown statuses as unverified; a Setup tab for server, Health access, consent, sync and
  the Google Health connection.
- **Deployment** (`src/deployment/`): one GCP L4 VM running Caddy (automatic
  HTTPS), the API, PostgreSQL and Ollama (`qwen3:8b`) in Compose, with a dedicated network
  exposing only 443, per-user rate limits and two-hour auto-stop. Stopped between sessions.
- **Evaluation** (`src/api-service/eval/`): synthetic question sets and in-process evaluation
  runs; observed numbers and failures are in
  [src/api-service/eval/RESULTS.md](src/api-service/eval/RESULTS.md).
- **Data pipeline** (`src/synthea-generator/`, `src/data-collector/`, `src/data-processor/`,
  `src/data-synthesizer/`, `configs/`, `data/`): real Apple Watch and Fitbit datasets mapped to
  the canonical schema, a hybrid synthetic cohort calibrated on them, and versioned datasets
  (manifests in Git, data in DVC). See "Data pipeline and versioning" below.
- **Reference library (RAG)** (`knowledge/`, `src/api-service/healthops/knowledge/`,
  `src/api-service/scripts/knowledge/`): nine licence-checked public sources plus three project
  notes, fetched by manifest with sha256 verification, chunked at sentence boundaries, embedded
  with `nomic-embed-text` through Ollama and stored in **pgvector** (PostgreSQL 17 with an HNSW
  cosine index, in the same database as the health records; no separate vector-database
  container). The assistant's `lookup_reference` tool retrieves the top passages above a
  similarity threshold; answers quote the retrieved chunk verbatim within each source's
  quotation limit and are labelled as general reference material, never as an assessment of the
  person's values. See "Reference library (RAG)" below.
- **Not included**: conversation storage, background or scheduled sync, deletion sync,
  production identity, vLLM or Kubernetes.

The debug page `GET /debug/assistant` is a local verification interface, not the iOS feature.
The existing `AppleHealthKitMVP` prototype outside this repository was inspected for mapping
and API requirements but was not copied or modified. All committed sample data is synthetic.

## Development history (the status described in each paragraph is the status at that time)

The first slice was the **Python FastAPI + PostgreSQL** backend, with Pydantic validation,
SQLAlchemy persistence, Alembic migrations, a locked uv environment and Docker Compose,
accepting canonical observations and retrieving the authenticated user's history.
The second slice added the three deterministic history tools in the same process, verified
with synthetic records only; at that time no device-to-tool path had been exercised.
The third slice added the iOS upload adapter; the loop (HealthKit read -> consent -> FastAPI ->
PostgreSQL -> tools) was first exercised in the iOS Simulator with synthetic samples.
The fourth slice added the assistant with a scripted-model test suite and a separate model
evaluation; the cards-and-claims increment then removed model-written numbers from answers.
Later increments added the user-facing iOS screens, the cloud VM deployment (first with
synthetic accounts, then with the owner's own HealthKit data under explicit consent) and the
Google Health connector, which was verified once against the real service.

Start with the [API contract](docs/api-contract.md) and
[architecture and repository boundaries](docs/architecture.md).

## Running the system: three pipelines, one command each

HealthOps has three containerized pipelines with different lifecycles. Each runs with one
command from the repository root, and `make all` runs all three in order for a first-time setup.

| Pipeline | Command | What it runs | When to run it |
|---|---|---|---|
| Data | `make run` | synthea-generator → data-collector → data-processor → data-synthesizer: versioned raw, canonical and synthetic datasets with manifests | Only when the data or `configs/` change, under new version names in `.env`. On the committed versions it only checks their hashes and exits ("already built") |
| RAG | `make rag` | Fetch and verify the sources in `knowledge/sources.yaml`, chunk, embed with `nomic-embed-text`, store in pgvector | When `knowledge/sources.yaml` or `knowledge/own/` change; re-ingesting replaces each source's rows |
| Application | `make app` | PostgreSQL (pgvector), Alembic migrations and the API on `127.0.0.1:8000`; waits until `/health/ready` answers | Every time the system is used |

At run time only `make app` is needed. Data versions are immutable: they are pulled with DVC and
never regenerated under the same name, and the RAG vectors persist in the database volume
between restarts.

### First-time setup (one command)

Prerequisites:

- Docker with Compose v2, `make`, `curl` and [uv](https://docs.astral.sh/uv/) (DVC runs through
  `uvx`; nothing else to install).
- [Ollama](https://ollama.com) on the host with `nomic-embed-text` (`ollama pull nomic-embed-text`,
  for RAG). Building new data versions also needs `qwen3:4b`. On Linux and WSL the containers reach
  Ollama at `host.docker.internal:11434`, so Ollama must listen there (`OLLAMA_HOST=0.0.0.0`, or
  run Ollama in Docker with `-p 11434:11434`).
- A copy of the DVC store `healthops-dvc-store/` next to the repository folder (see
  [data/README.md](data/README.md)).
- About 2 GB of free disk plus the Docker images.

```bash
cp .env.example .env    # once: data versions and optional local settings
make all
```

`make all` runs four steps and stops at the first failure:

1. `make dvc-pull`: restores `raw-v1`, `canonical-v0.1` and `synthetic-v0.1` from the DVC store,
   checked against the hashes committed in Git. Committed versions are pulled, not rebuilt: a
   rebuild under the same names is refused, and the LLM-written context would differ.
2. `make run`: each data container logs its input and output versions and the Git commit, finds
   its version already built and exits with code 0 (seconds).
3. `make rag`: downloads only missing sources, checks each against its sha256, and ingests
   12 sources (570 chunks) into pgvector.
4. `make app`: starts the API and prints `API ready: http://127.0.0.1:8000/docs`.

Afterwards, day to day: `make app` to start, `docker compose stop` to stop (data and vectors
stay). Asking the assistant (`POST /v1/assistant/ask`) also needs Ollama with `qwen3:8b` and the
assistant settings described under "Reproducing this project"; without them the API runs and
that endpoint answers 503. To build new data versions instead of pulling them, set new names in
`.env`, run `make run` with Ollama serving `qwen3:4b`, then `make dvc-track` (see below).

## Data pipeline and versioning

```mermaid
flowchart LR
  subgraph sources[External sources]
    Z[NetHealth Fitbit CSV<br/>Zenodo, CC BY 4.0]
    P[BIDSleep Apple Watch<br/>PhysioNet, ODC-By]
  end
  SG[synthea-generator<br/>Synthea JAR] -->|patients, conditions, medications| RAW
  Z --> DC[data-collector<br/>checksum-verified download]
  P --> DC
  DC --> RAW[(raw-v1)]
  RAW --> DP[data-processor<br/>canonical schema]
  DP --> CAN[(canonical-v0.1<br/>parquet)]
  CAN --> DS[data-synthesizer<br/>calibrate, baselines, trajectories,<br/>LLM context, device models, missingness]
  RAW -->|Synthea profiles| DS
  LLM[Ollama qwen3:4b on the host<br/>falls back to seed library] -.->|life events only| DS
  DS --> SYN[(synthetic-v0.1<br/>parquet)]
  RAW & CAN & SYN --> M[data/manifests/*.yaml<br/>hashes, configs, Git commit]
  RAW & CAN & SYN --> DVC[DVC remote<br/>.dvc pointers in Git]
```

| Container | Input version | Output version | What it does |
|---|---|---|---|
| `synthea-generator` | - | `raw-v1` (`synthea/`) | Runs Synthea v3.3.0 (pinned by SHA-256) for synthetic patients; settings in `configs/baseline.yaml` |
| `data-collector` | - | `raw-v1` | Downloads NetHealth and BIDSleep, verifies each file against the publisher's checksum, writes `data/manifests/raw-v1.yaml` |
| `data-processor` | `raw-v1` | `canonical-v0.1` | NetHealth -> provider `google_health`, BIDSleep -> provider `healthkit`; validated canonical rows in parquet |
| `data-synthesizer` | `canonical-v0.1` | `synthetic-v0.1` | Calibrates on canonical data and generates Apple Watch, Fitbit and paired synthetic users |

Run the whole pipeline with one command from the repository root (Docker with Compose v2):

```bash
cp .env.example .env    # data versions and the LLM endpoint (host Ollama by default)
make run                # = docker compose --profile data up --build --attach-dependencies data-synthesizer
```

Every data container logs its versions on start, for example
`[data-processor] INPUT_DATA_VERSION=raw-v1 OUTPUT_DATA_VERSION=canonical-v0.1 GIT_COMMIT=...`.
A finished version is immutable: rerunning with the same configuration skips it, and changing
a config without a new `OUTPUT_DATA_VERSION` stops with an error. After a run, version the
data with DVC and commit the pointers:

```bash
make dvc-track          # dvc add each new version (+ description), then dvc push
git add data/manifests data/**/*.dvc && git commit
make dvc-pull           # restore the data the committed pointers describe from the DVC remote
```

How to get the data, the canonical schema, the version naming and what each manifest
records are in [data/README.md](data/README.md); generator parameters are in `configs/`.
The committed versions are `raw-v1`, `canonical-v0.1` and `synthetic-v0.1` (5000 synthetic users).

## Reference library (RAG)

```mermaid
flowchart LR
  M[knowledge/sources.yaml<br/>licence-checked manifest, sha256] --> F[fetch_sources.py<br/>download + verify]
  O[knowledge/own/*.md<br/>project notes] --> C
  F --> R[(src/api-service/.local/knowledge/raw<br/>never committed)] --> C[text.py<br/>HTML / PDF / Markdown / JSON extraction,<br/>chunks 400-1800 chars at sentence boundaries]
  C --> E[embeddings.py<br/>nomic-embed-text 768-d via Ollama /api/embed] --> V[(pgvector<br/>reference_chunks, HNSW cosine)]
  Q[question] --> T[lookup_reference tool<br/>top 3, cosine >= 0.55] --> V
  T --> K[reference cards] --> A[verified answer:<br/>verbatim quote within the source's limit + link]
```

Run the whole RAG pipeline with one command from the repository root. It needs an Ollama on
the host with the embedding model (`ollama pull nomic-embed-text`) and the API stack's database
(started on demand by Compose):

```bash
make rag                # = docker compose --profile rag run --rm --build rag-ingest
```

The container prints one line per source (`ingested <id>: <n> chunks (<licence>; quote limit
<chars>)`) and the totals; the committed run log and a complete retrieval example (question,
retrieved passages with similarity, final answer) are in `src/api-service/examples/`. The same
two scripts run on the host from `src/api-service/` (`uv run python scripts/knowledge/fetch_sources.py`,
then `... ingest.py`) and on the cloud VM (`remote.sh knowledge`). Third-party texts are never
committed; `knowledge/README.md` lists every source with its licence and quotation limit, and
`src/api-service/eval/RESULTS.md` has the reference evaluation set (8 questions) results on
the Mac and on the L4 VM. Why pgvector and not a separate vector database: the corpus is small
(12 sources, 570 chunks), the health records, users and tokens already live in PostgreSQL, one
container less to secure and back up, and migrations and the Docker test suite cover the
vector table like any other table.

Screenshots of the running local stack, the `make rag` run and the API documentation page are
in [docs/screenshots/](docs/screenshots/README.md).

## Quick start (Mac/Linux)

Prerequisites: Docker Engine/Desktop with Compose, `uv`, and Python 3.12 (uv can install it).
Compose commands run from the repository root; `uv` commands for the API run from
`src/api-service/`. Ports 8000 and 55432 must be available.

```bash
docker compose up -d --build api
docker compose ps
(cd src/api-service && uv sync --locked)
```

Compose starts PostgreSQL, runs `alembic upgrade head` as a one-shot migration, then starts
the API. PostgreSQL and API ports bind to **127.0.0.1 only**. The fixed database password
in Compose is local-only; never expose this stack on the internet or a shared network.

- API documentation: http://127.0.0.1:8000/docs
- Process liveness: http://127.0.0.1:8000/health/live
- Database/schema readiness: http://127.0.0.1:8000/health/ready

Bootstrap one local demo user (no public registration endpoint):

```bash
cd src/api-service
PYTHONPATH=. uv run healthops create-user --name demo --output .local/demo-credentials.json
uv run python scripts/smoke.py
```

The credential file is created with permissions `0600`, ignored by Git, and never printed by
the smoke script. Creating the same output path twice fails instead of overwriting credentials.
The script inserts two synthetic observations, replays them, queries history, and calls the
three tool endpoints. Each run uses fresh synthetic IDs and leaves its records in the demo database.

To explore protected routes in Swagger, read your local credential file yourself and paste
its `token` value into **Authorize**. Do not share the file or paste credentials into issues/chat.
The seven-day expiry is our local development policy, **not** Google's OAuth token lifetime.
After expiry, issue a new token for the same `user_id` to retain access to existing history:

```bash
PYTHONPATH=. uv run healthops issue-token --user-id YOUR_LOCAL_USER_UUID --output .local/renewed-credentials.json
uv run python scripts/smoke.py --credentials .local/renewed-credentials.json
```

Issuing a new token does not revoke earlier tokens. This CLI is a trusted local operator tool,
not a production login or token-refresh endpoint.
Revoke a token using the `token_id` from that file:

```bash
PYTHONPATH=. uv run healthops revoke-token --token-id YOUR_LOCAL_TOKEN_UUID
```

The host-side CLI defaults to `localhost:55432`; containers use `db:5432`. Optional local
overrides are described in `.env.example`. `.env` is never committed or copied into the image.

Host commands run from `src/api-service/` and explicitly set `PYTHONPATH=.`: on this Mac, the generated editable-install
`.pth` file was repeatedly marked hidden, which made Python ignore it. This local workaround
loads the checked-out source without relying on that file. Pytest config sets the same path.
The Linux container installation was verified independently and does not need this workaround.

## Reproducing this project (for teammates)

Everything needed is in this repository except secrets and private data, which are never
committed: `.env`, `.env.cloud`, `.local/` (credential files, VM settings, evaluation raw
outputs), and the local learning notes under `docs/learning/`. Real health data lives only on
the owner's cloud disk and phone. Start from a Git clone, not from a copied folder, so the
ignore rules and the policy tests apply.

| Goal | What you need | Steps |
|---|---|---|
| Server, tools and tests | Docker with Compose, `uv` | Quick start above; then "Tests and checks" (host suite, Docker suite). |
| Assistant with a real model | Ollama with `qwen3:8b` on your machine | Set the assistant variables from `.env.example`; run `src/api-service/scripts/eval_assistant.py --set protocol` to see the orchestrator work on synthetic data; read `src/api-service/eval/RESULTS.md` for what to expect. |
| iOS app in the Simulator | Xcode 26, optional XcodeGen | `src/frontend-app/HealthOpsUploader/README.md`; debug builds seed synthetic HealthKit samples; the Simulator talks to the local stack on `127.0.0.1:8000`. |
| iOS app on a phone | An Apple developer account (a free personal team works for seven days), a phone in Developer Mode | Pass your own `DEVELOPMENT_TEAM` to `xcodebuild`; nothing about teams is committed. |
| Data pipeline | Docker with Compose; about 2 GB free disk for the three versions and their DVC copy (more with motion data); Ollama with `qwen3:4b` for LLM context | "Data pipeline and versioning" above; `data/README.md`. |
| Cloud GPU deployment | Your own Google Cloud project with billing, GPU quota and, for Fitbit, a Google Health API OAuth client | `docs/cloud-dev-deployment.md`, section "First-time setup"; copy `src/deployment/cloud/vm.env.example` to `.local/cloud/vm.env`. Costs money; the scripts refuse billable actions without `--yes`. |

Expected results are documented, not promised: test counts are in this file, model behaviour in
`src/api-service/eval/RESULTS.md`, and the deployment's observed numbers in the deployment document.

## Tests and checks

```bash
# Fast schema/tool/unit tests, no database required (from src/api-service/):
cd src/api-service
uv run pytest -q tests/test_schema.py tests/test_tools.py tests/test_period_comparison.py tests/test_assistant.py tests/test_assistant_model.py tests/test_assistant_toolbox.py tests/test_assistant_cards.py tests/test_assistant_limits.py tests/test_assistant_fixtures.py tests/test_knowledge.py tests/test_knowledge_manifest.py tests/test_debug_page_dom.py tests/test_eval_sets.py tests/test_ios_contract.py
uv run ruff check . && uv run ruff format --check .
cd ../..

# Data containers (each has its own environment):
(cd src/data-processor && uv run pytest -q)
(cd src/data-synthesizer && uv run pytest -q)

# Repository policy (host, needs Git):
uv run --directory src/api-service pytest -q ../../scripts/tests
python3 scripts/check_public_content.py

# Application suite against a separate real PostgreSQL database:
docker compose --profile test build test
docker compose --profile test run --rm test
docker compose --profile test stop test-db
```

The `test-db` service has no host port and uses ephemeral tmpfs storage. Tests migrate it with
Alembic and create fresh synthetic users; they never truncate the demo database. Outside
Compose, database tests skip unless `HEALTHOPS_TEST_DATABASE_URL` is set to a dedicated database
named `healthops_test`. Do not interpret skipped integration tests as a full pass.

Tests cover timezone/unit validation, SDNN vs RMSSD, authorization, cross-user reads/deletes,
expired/revoked tokens, exact and concurrent replay, conflict rollback, filters/pagination,
safe validation errors, credential-file permissions, and migration/model consistency.
Tool tests cover DST day lengths, local-vs-UTC dates, null-not-zero missing days, unweighted
sample means, unsupported metric/aggregation pairs, interval overlap across days and outside
the window (same verdict regardless of window size), zero-length intervals, vendor daily record
alignment, separate providers, identity injection, date-range overflow and explicit limits.
Period-comparison tests cover mean-of-daily-means versus pooled means, daily-total preference
without fallback on conflicts, zero totals, unused vendor summaries, provider union with null
sides, non-overlapping windows and the shared unique-record budget.
Assistant tests use a scripted model: identity and timezone injection, server-resolved dates,
one retry on invalid arguments, unknown tools, a wall-clock deadline that includes queueing,
whole-request context budget, evidence budget, per-tool insufficient-data judgement, decline
handling, model errors and the today override; the HTTP adapter has protocol tests with a mock
transport; the evaluation sets are checked against the time semantics and the synthetic
history; the integration test runs real tools under the token identity. `src/api-service/tests/test_ios_contract.py` validates the Swift adapter's encoded output against the Python
schema; on a host with Swift it regenerates the fixture, elsewhere that half is skipped.
The Swift package has its own tests (`cd src/frontend-app/HealthOpsUploader && swift test`) for mapping and
the sync engine (first sync, no-op incremental sync, replay, failure with retained pending page,
lost response, conflict, consent filter, deletions, scope isolation).
Repository-policy tests run on the host with Git, separately from the application tests in
the container (counts before the template migration: host 181 passed, container 221 passed,
Swift 51; after it, on 2026-10-18: api-service host 177 passed and 49 database tests skipped,
repository policy 8 passed; the container and Swift suites were not re-run; after adding the
reference library on 2026-10-19: api-service host 188 passed and 2 skipped, container 238 passed
and 5 skipped against the pgvector test database, Swift 52, repository policy 8).
The application image does not install Git for repository checks.

## Local development without rebuilding the API

```bash
# Stop only the container API to free port 8000; keep the database running.
docker compose stop api
cd src/api-service
PYTHONPATH=. uv run alembic upgrade head
PYTHONPATH=. uv run uvicorn healthops.main:app --host 127.0.0.1 --port 8000 --reload --no-access-log
```

Use the same database URL for the migration, CLI and API. Schema changes require a reviewed
Alembic migration; application startup does not silently create tables.

## Persistence and stopping

```bash
docker compose stop
# Start again, retaining the named PostgreSQL volume:
docker compose up -d
```

The named volume `healthops-local_postgres_data` survives container restarts/recreation.
Do not remove volumes (`down -v`) unless you deliberately intend to erase local history.
No cloud resources are created by these instructions. The current database is not encrypted
at the application layer and uses a local admin database account; use only synthetic data
until the security/deployment milestone is complete.

## Repository layout

```text
src/
  api-service/          FastAPI ingestion, tools, assistant, operator CLI (Dockerfile, pyproject, tests)
    healthops/            Python package (import name healthops.*)
    migrations/           Service-owned PostgreSQL schema history (Alembic)
    eval/                 Synthetic assistant evaluation sets, rubric and history generator
    examples/             Synthetic request fixture and tool response examples
    scripts/              Local smoke test, assistant evaluation, synthetic seeding, RAG fetch + ingest (scripts/knowledge/)
  frontend-app/
    HealthOpsUploader/    Swift package (core + tests), SwiftUI app, XcodeGen spec and project
  deployment/
    cloud/                Compose, Caddy, startup and env templates for the single-GPU VM
    scripts/              gcloud wrapper (vm.sh) and on-VM helper (remote.sh)
  synthea-generator/    Synthea run for synthetic patients (raw data version)
  data-collector/       Real dataset download and checksum verification (raw data version)
  data-processor/       Raw -> canonical parquet
  data-synthesizer/     Canonical -> hybrid synthetic cohort
configs/                Synthetic generator configuration (baseline, trajectory, devices, ...)
data/                   README, manifests and DVC pointers; dataset contents live in DVC
knowledge/              RAG corpus description: source manifest (licences, sha256) and the project's own notes
scripts/                Publication check (+ its tests) and DVC tracking helper
docs/                   Public English API contract, architecture and deployment notes
docker-compose.yml      API stack, isolated test services, the RAG ingest (profile rag) and the data pipeline (profile data)
Makefile                make run / rag / dvc-track / dvc-pull
```

Each `src/<service>/` follows the template layout: `Dockerfile`, `pyproject.toml` + `uv.lock`,
`README.md`, source and `tests/`. Python imports in the API remain `healthops.*`. Template
folders without code yet (mcp-service, model-training, ml-workflow, model-deploy) are not
created, so nothing empty is presented as implemented.

## Publication policy

Public source, comments, documentation, filenames and configuration must be English.
Local learning notes under `docs/learning/` are excluded from Git and Docker build contexts.
Public documents must not link to those unpublished notes. Keep credentials in `.local/`
and never force-add ignored files.

Run `python3 scripts/check_public_content.py` before committing. It checks tracked files
and non-ignored untracked files for Han characters and forbidden local-only paths, including
their staged versions. The repository-content workflow checks tracked files after a push
or pull request; that workflow is a backstop, not protection against publishing before CI runs.
Git ignore rules do not untrack previously committed files. No local learning notes were
tracked when this policy was introduced. This language/path check is not a secrets scanner
or a full English-language detector; manually review the staged diff before pushing.

Planned, not implemented: background or scheduled sync, deletion sync, further tools (workout
history, window averages as a claim type), user default timezones, production identity,
conversation storage, vLLM serving, Kubernetes or Terraform. To try the assistant locally, run Ollama with `qwen3:8b` and set the assistant variables from
`.env.example` (native Ollama backend with thinking off is the verified configuration; the
OpenAI-compatible endpoint ignores the thinking flag and Qwen3's reasoning then exhausts the
output budget). Observed results and the exact configuration are in
[src/api-service/eval/RESULTS.md](src/api-service/eval/RESULTS.md); they are small-sample numbers for a local Q4 model,
not deployment measurements.
