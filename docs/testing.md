# Testing strategy and how to run the tests

Every Python service has its own `tests/` folder and runs under `pytest` with coverage; the iOS
package has a Swift test target. GitHub Actions runs everything except the Swift tests on every
push and pull request ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)). Counts and
percentages below are from CI run `45061958046` on `milestone4` (2026-11-22).

## Tools

| Tool | Used for |
|---|---|
| pytest 8, pytest-cov 7 (coverage.py) | All Python tests and coverage; `fail_under = 50` on the API service |
| FastAPI `TestClient` | HTTP tests against the real app in-process |
| PostgreSQL 17 + pgvector (`pgvector/pgvector:pg17`) | Integration and system tests: Compose `test-db` locally, a service container in CI |
| `ScriptedChatModel` (`healthops/assistant/model.py`) | A stand-in for the LLM with scripted turns; the router, tools, verification and cards run unchanged |
| `httpx.MockTransport`, fakes in each `tests/` | Network and process stand-ins for the data containers (no downloads, no Java, no GCP) |
| ruff | Lint (`E, F, I, UP`) and format check on every service |
| XCTest (`swift test`) | The iOS package, on macOS |
| GitHub Actions, `astral-sh/setup-uv` | CI runner; locked `uv sync` so the lockfiles are the only dependency source |

## Test levels and where they live

| Level | What it exercises | Where | CI |
|---|---|---|---|
| **Unit** | One function or module with explicit inputs: schemas, tool arithmetic, routing grammar, claim verification, guards, model adapters, CLI parsing, data mapping | `src/api-service/tests/` (all files not listed below), `src/data-processor/tests/`, `src/data-synthesizer/tests/`, `src/data-collector/tests/`, `src/synthea-generator/tests/`, `src/model-training/tests/`, `src/ml-workflow/tests/` | yes |
| **Integration** | Several real components together: the app on a migrated PostgreSQL with real authentication, tools, the Google connector against a fake Google, the pgvector store, the real Transformer predictor loaded through `Settings`, the assistant with a scripted LLM, a configured-but-unreachable model endpoint | `src/api-service/tests/test_api.py`, `test_tools_api.py`, `test_assistant_api.py`, `test_assistant_interaction_http.py`, `test_reconcile_api.py`, `test_google_health_connection.py`, `test_knowledge_store.py`, `test_upload_environment.py`, `test_synthetic_import.py`, `test_integration_flow.py` (marker `integration`) | yes, 60 tests on the service container |
| **System** | One user's journey over HTTP on the real app and database: operator creates the account with the CLI → the app's upload (the committed iOS payload, replay-safe) → six weeks of committed synthetic history → Overview tools → a verified answer → a cross-device estimate with its red flag → token revoked, app locked out | `src/api-service/tests/test_system_user_journey.py` (markers `integration`, `system`) | yes |
| **Contract / parity** | Swift encoding against the Python schema; serving model against training model; mirrored modules identical; CI pipeline compiles; deployment config refuses unsafe values; repository content policy | `test_ios_contract.py`, `test_reconcile_model.py`, `model-training/tests/test_writer_experiment.py`, `data-processor/tests/test_versioning.py`, `ml-workflow/tests/`, `scripts/tests/` | yes |
| **iOS unit** | Mapper, sync engine with a fake HealthKit and fake server, contracts, conversation state, charts | `src/frontend-app/HealthOpsUploader/Tests/HealthOpsCoreTests/` (71 tests) | **no**, see below |

The LLM is never called in tests. Model quality is measured separately by the evaluation sets
under `src/api-service/eval/` against a running model, with raw outputs kept out of Git.

## Results on `milestone4` (CI)

| Service | Tests | Coverage | Note |
|---|---|---|---|
| api-service | 803 passed, 3 skipped | 95 % | threshold 50 % enforced; skips are the two Swift-building tests and one parity test run in its own CI step |
| data-processor | 27 | 99 % | |
| ml-workflow | 14 | 99 % | compiles the pipeline; submit path against fake Vertex clients |
| data-synthesizer | 24 | 98 % | LLM context with a scripted model |
| synthea-generator | 6 | 98 % | Java replaced by a fake process |
| data-collector | 9 | 93 % | downloads replaced by an in-process HTTP stand-in |
| model-training | 134 | `training/` 96 %, `writer_dpo/` 57 % (combined 69 %) | see "model-training" below |
| repository policy (`scripts/tests`) | 44 | | |

## Running the tests locally

Prerequisites: `uv`; Docker for the database suites. Run `uv` inside the service folder.

```bash
# API service, unit tests only (database tests skip without a test database):
cd src/api-service
uv run pytest -q tests --cov                 # coverage table in the terminal, threshold 50 %
uv run pytest -q tests --cov --cov-report=html:.local/coverage/html   # then open .local/coverage/html/index.html
uv run ruff check . && uv run ruff format --check .

# API service, everything including the 60 integration tests and the system test, in Docker
# against an ephemeral PostgreSQL (the same image and migrations as the application):
cd ../..
docker compose --profile test build test
docker compose --profile test run --rm test

# The same on the host with your own dedicated database (it must be named healthops_test):
HEALTHOPS_TEST_DATABASE_URL=postgresql+psycopg://healthops:pw@localhost:5432/healthops_test \
  uv run --directory src/api-service pytest -q tests
uv run --directory src/api-service pytest -q -m system      # only the user journey
uv run --directory src/api-service pytest -q -m integration # only the database-backed tests

# Serving/training parity (needs pandas from the training service):
uv run --directory src/api-service --with pandas pytest -q tests/test_reconcile_model.py

# Repository policy and public-content check (from the repository root):
uv run --directory src/api-service pytest -q ../../scripts/tests
python3 scripts/check_public_content.py

# Every other Python service, with its coverage table:
for s in data-processor data-synthesizer data-collector synthea-generator model-training ml-workflow; do
  (cd src/$s && uv run pytest -q --cov && uv run ruff check . && uv run ruff format --check .)
done
(cd src/model-training && uv run coverage report --include='training/*')    # the served path alone

# iOS package (macOS with Xcode):
(cd src/frontend-app/HealthOpsUploader && swift test)
```

## Where to see the results and coverage

- **CI**: GitHub → Actions → workflow "CI" → a run. The run's Summary page shows one coverage
  table per service (file, statements, missed, coverage, missing lines); model-training shows
  the combined table and then `training/` and `writer_dpo/` separately. Each job's log ends
  with the pytest line (`N passed, M skipped`) and, for the API, "Required test coverage of 50.0%
  reached". The Artifacts section holds `<service>-coverage` with `coverage.xml`, the HTML report
  (`coverage-html/index.html`) and `test-results.xml` (JUnit, one entry per test).
- **Locally**: the terminal table from `--cov`, or the HTML report written by
  `--cov-report=html:<dir>`. Coverage configuration (`source`, threshold) is in each service's
  `pyproject.toml` under `[tool.coverage.*]`.

## What CI does

| Job | Steps |
|---|---|
| Repository content policy | `scripts/check_public_content.py --tracked` |
| API service | pgvector/pg17 service container; `uv sync` with the `synthetic` and `reconcile` extras (CPU torch); ruff check and format; the full suite with coverage (threshold 50 %), XML + HTML + JUnit reports; the parity test with pandas; `scripts/tests`; coverage table to the job summary; artifacts |
| One job per service (model-training, data-processor, data-synthesizer, ml-workflow, data-collector, synthea-generator) | `uv sync`; ruff check and format; pytest with coverage (reported, no threshold); summary and artifacts |
| Container build | `docker compose config` from the repository root and from `src/`; `docker build` of the API image as the test profile builds it |

No job contacts Google Cloud; the W&B tracker is disabled in tests, Vertex and Secret Manager
clients are replaced by fakes, and the data-collector's downloads go to an in-process stand-in.

## Limits and decisions

- **iOS tests are not in CI.** The package declares iOS and macOS platforms only, so the Linux
  Swift toolchain on the Ubuntu runner cannot build it. `swift test` runs on a Mac with Xcode
  (71 tests). What CI does check is the committed fixture that the Swift code generates
  (`test_ios_contract.py::test_committed_fixture_is_a_valid_batch`), so the Swift encoding is
  still validated against the Python schema on every push; the two tests that regenerate the
  fixture by building the package skip off macOS. A macOS runner would close this gap at the
  cost of a slower, paid job; it was not added for this milestone.
- **The LLM is scripted.** CI has no model server. Tests prove the wiring (routing grammar,
  tool execution, verification, cards, status codes), not answer quality; that is the
  evaluation sets' job.
- **model-training coverage is read per package.** `training/` (the reconciliation models,
  evaluation and the Vertex entry point, the served path) is at 96 %. `writer_dpo/` is the
  experimental writer fine-tuning toolchain (NeMo DPO launch, Vertex and GCS orchestration,
  registry); it is validated mostly by its end-to-end runs on Vertex and its unit tests cover
  parameter validation, snapshots and the registry (57 %). Three of its files are byte-for-byte
  mirrors of API modules that are tested in the API suite at 94 to 96 %.
- **Frontend tests** are the iOS unit tests above and the Python contract tests; there is no
  browser frontend to drive with Playwright. The system test plays the app's role over HTTP with
  the app's own committed payload.
- **Skipped in CI**: 3 API tests (the two Swift-building tests and the pandas parity test, which
  runs in its own step). Nothing is skipped silently: each skip carries its reason.
