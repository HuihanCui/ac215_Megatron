# Testing strategy and how to run the tests

Every Python service has its own `tests/` folder and runs under `pytest` with coverage; the iOS
package has a Swift test target. GitHub Actions runs everything except the Swift tests on every
push and pull request ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)). Counts and
the original service counts and percentages below are from CI run `45061958046` on `milestone4` (2026-11-22).

## Vertex startup check

On each push and pull request, the `vertex-startup` job runs `make web-demo` with
a synthetic database, a dummy project and a placeholder ADC file. Restrictive file
permissions exercise the images' non-root users. The job checks API readiness, reads
the initialized gateway configuration and constructs both the chat and writer adapters.
It also starts the application module with the rendered GKE ConfigMap in an isolated
container. A real Vertex request and Workload Identity require a separate cloud smoke test.

## Tools

| Tool | Used for |
|---|---|
| pytest 8, pytest-cov 7 (coverage.py) | All Python tests and coverage; `fail_under = 70` on API and backend services |
| FastAPI `TestClient` | HTTP tests against the real app in-process |
| PostgreSQL 17 + pgvector (`pgvector/pgvector:pg17`) | Integration and system tests: Compose `test-db` locally, a service container in CI |
| `ScriptedChatModel` (`healthops/assistant/model.py`) | A stand-in for the LLM with scripted turns; the router, tools, verification and cards run unchanged |
| `httpx.MockTransport`, fakes in each `tests/` | Network and process stand-ins for the data containers (no downloads, no Java, no GCP) |
| ruff | Lint (`E, F, I, UP`) and format check on every service |
| Playwright + Chromium, Node test runner, ESLint | Browser journey, UI error states, pure rendering rules, JavaScript lint |
| XCTest (`swift test`) | The iOS package, on macOS |
| GitHub Actions, `astral-sh/setup-uv` | CI runner; locked `uv sync` so the lockfiles are the only dependency source |

## Test levels and where they live

| Level | What it exercises | Where | CI |
|---|---|---|---|
| **Unit** | One function or module with explicit inputs: schemas, tool arithmetic, routing grammar, claim verification, guards, model adapters, CLI parsing, data mapping | `src/api-service/tests/` (all files not listed below), `src/data-processor/tests/`, `src/data-synthesizer/tests/`, `src/data-collector/tests/`, `src/synthea-generator/tests/`, `src/model-training/tests/`, `src/ml-workflow/tests/` | yes |
| **Integration** | Several real components together: the app on a migrated PostgreSQL with real authentication, tools, the Google connector against a fake Google, the pgvector store, the real Transformer predictor loaded through `Settings`, the assistant with a scripted LLM, a configured-but-unreachable model endpoint | `src/api-service/tests/test_api.py`, `test_tools_api.py`, `test_assistant_api.py`, `test_assistant_interaction_http.py`, `test_reconcile_api.py`, `test_google_health_connection.py`, `test_knowledge_store.py`, `test_upload_environment.py`, `test_synthetic_import.py`, `test_integration_flow.py` (marker `integration`) | yes, 79 tests on the service container |
| **System** | One user's journey over HTTP on the real app and database: operator creates the account with the CLI → the app's upload (the committed iOS payload, replay-safe) → six weeks of committed synthetic history → Overview tools → a verified answer → a cross-device estimate with its red flag → token revoked, app locked out | `src/api-service/tests/test_system_user_journey.py` (markers `integration`, `system`) | yes |
| **Contract / parity** | Swift encoding against the Python schema; serving model against training model; mirrored modules identical; CI pipeline compiles; deployment config refuses unsafe values; repository content policy | `test_ios_contract.py`, `test_reconcile_model.py`, `model-training/tests/test_writer_experiment.py`, `data-processor/tests/test_versioning.py`, `ml-workflow/tests/`, `scripts/tests/` | yes |
| **Browser system / UI** | Real browser -> gateway -> API -> PostgreSQL with a scripted LLM; error/card states injected separately | `src/web-frontend/tests/`, `scripts/test_web_browser.sh` | yes, `web-frontend` job |
| **iOS unit** | Mapper, sync engine with a fake HealthKit and fake server, contracts, conversation state, charts | `src/frontend-app/HealthOpsUploader/Tests/HealthOpsCoreTests/` (71 tests) | **no**, see below |

The LLM is never called in tests. Model quality is measured separately by the evaluation sets
under `src/api-service/eval/` against a running model, with raw outputs kept out of Git.

## Results on `milestone4` (CI)

From [CI run 46983485578](https://github.com/HuihanCui/ac215_Megatron/actions/runs/46983485578)
on commit `f1ef06e` (2026-12-02), all 18 jobs green. Coverage is `pytest-cov` line coverage as
printed by each job; every Python service enforces `fail_under = 70`.

| Service | Tests | Coverage | Note |
|---|---|---|---|
| api-service | 957 passed, 21 skipped | 92 % | skips are tests gated on tools or opt-ins absent on the runner (Swift build, live Vertex opt-in, training checkout); the serving/training parity test runs in its own step (2 passed) |
| web-frontend | 56 gateway tests, 6 Node rendering tests, 23 Chromium browser tests | gateway 98 % | browser journeys against the real API and an isolated PostgreSQL |
| data-processor | 27 | 99 % | |
| ml-workflow | 50 | 89 % | compiles the pipeline; submit, trigger, champion and bundle controls against fakes |
| data-synthesizer | 38 | 98 % | per-user LLM schedules with a scripted model |
| synthea-generator | 6 | 98 % | Java replaced by a fake process |
| data-collector | 9 | 93 % | downloads replaced by an in-process HTTP stand-in |
| model-training | 176 | `training/` 97 %, `writer_dpo/` 71 % (combined 80 %) | see "model-training" below |
| repository policy (`scripts/tests`) | 168 | | run inside the api-service job |

## Running the tests locally

Prerequisites: `uv`; Docker for the database suites. Run `uv` inside the service folder.

```bash
# API service, unit tests only (database tests skip without a test database):
cd src/api-service
uv run pytest -q tests --cov                 # coverage table in the terminal, threshold 70 %
uv run pytest -q tests --cov --cov-report=html:.local/coverage/html   # then open .local/coverage/html/index.html
uv run ruff check . && uv run ruff format --check .

# API service, everything including the 79 integration tests and the system test, in Docker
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
  with the pytest line (`N passed, M skipped`) and, for the API, "Required test coverage of 70.0%
  reached". The Artifacts section holds `<service>-coverage` with `coverage.xml`, the HTML report
  (`coverage-html/index.html`) and `test-results.xml` (JUnit, one entry per test).
- **Locally**: the terminal table from `--cov`, or the HTML report written by
  `--cov-report=html:<dir>`. Coverage configuration (`source`, threshold) is in each service's
  `pyproject.toml` under `[tool.coverage.*]`.

## What CI does

| Job | Steps |
|---|---|
| Repository content policy | `scripts/check_public_content.py --tracked` |
| API service | pgvector/pg17 service container; `uv sync` with the `synthetic` and `reconcile` extras (CPU torch); ruff check and format; the full suite with coverage (threshold 70 %), XML + HTML + JUnit reports; the parity test with pandas; `scripts/tests`; coverage table to the job summary; artifacts |
| One job per service (model-training, data-processor, data-synthesizer, ml-workflow, data-collector, synthea-generator) | `uv sync`; ruff check and format; pytest with coverage (70 % minimum); summary and artifacts |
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
  evaluation and the Vertex entry point, the served path) is at 97 %. `writer_dpo/` is the
  experimental writer fine-tuning toolchain (NeMo DPO launch, Vertex and GCS orchestration,
  registry); it is validated mostly by its end-to-end runs on Vertex and its unit tests cover
  parameter validation, snapshots and the registry (71 %). Three of its files are byte-for-byte
  mirrors of API modules that are tested in the API suite at 94 to 96 %.
- **Frontend tests** now include Chromium journeys for the synthetic browser demo, alongside
  iOS unit and Python contract tests. Browser journeys use real authentication, ingestion,
  summary tools and PostgreSQL; only the LLM is scripted. UI error cases deliberately intercept
  individual responses. They do not measure live model quality, Safari/Firefox compatibility,
  accessibility certification or cloud deployment.
- **Skipped in CI**: 3 API tests (the two Swift-building tests and the pandas parity test, which
  runs in its own step). Nothing is skipped silently: each skip carries its reason.

## Browser demo verification (local, 2026-11-25)

The new `web-frontend` GitHub Actions job runs JavaScript rules and lint, gateway coverage,
then a real Chromium/API/PostgreSQL journey. The build job also builds the frontend image and
validates both demo and browser-test Compose configurations. This workflow was subsequently pushed as `fc592393b1b617d60c442748baebaf7745b97dcf`;
[CI run 45764061391](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45764061391)
passed all 10 jobs. The earlier counts above remain historical baselines, not measurements of
the current uncommitted closeout increment.

Local checks: 22 gateway tests passed with 100% Python gateway coverage, and 5 JavaScript rule
tests passed. This is not coverage of browser JavaScript. The gateway tests verify authentication,
synthetic-only access, the route allowlist, body limits, public metadata, forwarding, and failure
status preservation. The JavaScript tests verify zero versus missing/unusable data, source
separation, daily-value precedence, DST-safe calendar arithmetic, explanation labels and explicit
clarification selections.

All 9 browser tests passed. They cover the real journey (charts, question, evidence and clarification), HTTP errors
including 200/model_error, five card kinds with unsafe text/URL inputs, a mobile empty range,
expired credentials, and source changes invalidating pending clarification. See
[the web README](../src/web-frontend/README.md#development-and-verification) for commands and
isolation. Screenshots stay under the ignored frontend `.local/browser-artifacts/` directory;
GitHub uploads only coverage and JUnit reports.

`make web-demo` was run locally: the initializer inserted 231 synthetic observations; its next
run reported 231 duplicates and zero new inserts. The dedicated database, API and frontend
passed readiness checks. The API initializer tests validate generated records, gaps, zeroes,
DST, frozen dates, manifest rejection, and local synthetic target restrictions. These tests
complement the observed Compose initialization; they do not establish model answer quality.

The 5 initializer tests and 44 repository policy tests passed locally. One additional live
request used the already installed `qwen3:8b` through host Ollama and the Compose gateway/API:
an explicit-date Google Health steps question returned HTTP 200, `answered`, `verified`, and
one evidence card with the seeded 4,750-step value. This single smoke test is not an evaluation
of general answer quality. Raw output is local-only. The demo does not install RAG sources or
the reconciliation checkpoint, so rendering tests for those cards do not claim that those
features are enabled in this profile.

The API regression run against the isolated test database finished with **786 passed,
7 skipped, 2 deselected**, at **89.56%** coverage (50% threshold). This local environment used
locked base/dev dependencies, without the optional synthetic/reconciliation/parity dependencies;
its skips and coverage are not comparable to the full-extras CI baseline above. The two
explicitly deselected tests regenerate Swift fixtures and stalled in the synced macOS workspace.
Committed Swift fixtures were still checked. Other service suites and the full-extras Compose
test runner were not rerun for this browser increment.

## Single-window routing and dedicated Writer follow-up (local, 2026-11-25)

The router now distinguishes changes within one date window from comparisons against another
window. Six opt-in real `qwen3:8b` routing checks passed, including English/Chinese single-window
questions, an explicit two-window comparison, and missing-baseline/ambiguous-date clarification.
Run `uv run python scripts/eval_window_routes.py` inside the API service to reproduce these
synthetic, database-free checks. This small regression set is not a general routing benchmark.

Dedicated Writer integration preserves the base routing/tool model and sends only narrative
and editor requests to the configured Writer. Protocol tests check both normal generation and
one editor attempt. Bounded daily-card coverage completion is also restored: after the existing
repair attempt, only valid, already-fetched, exactly scoped evidence can gain a whole-window
summary. The missing-day regression verifies that a gap remains null and no extra query occurs.

The updated local API run passed **801 tests**, with **7 optional-dependency skips** and the
same **2 native Swift regeneration tests deselected**, at **89.66%** coverage. All **11 browser
tests** passed, including generated/fallback Writer identity labels; **44 policy tests** passed.
Public-content, lint, formatting, and diff checks passed. These are local observations, not a
new GitHub Actions run. A real synthetic request for resting-heart-rate changes over
2026-11-18 through 2026-11-24 returned `ready`, `summary`, `answered`, `verified`, `complete`,
and two evidence cards with Writer explicitly disabled for this routing-stage check.

The final synthetic end-to-end request used the restored Step 32 Writer through the local
Ollama service. Both the serving manifest and every model blob were checked against the
previously recorded SHA-256 digests before import. The same single-window question returned
`summary`, `complete`, `narrative_status=generated`, the dedicated Step 32 `narrative_model`,
and two evidence cards; the base `model` remained `qwen3:8b`. Its answer reported a 1 bpm
increase between the endpoints, consistent with both seeded sources. This is one observed
integration smoke test, not a general Writer-quality evaluation. The temporary model-retrieval
VM was stopped afterward; inference for this check ran locally.

## Shared timing and 15-day clarification (local, 2026-11-26)

The final API regression run passed **808 tests**, with **7 optional-dependency skips** and
**2 native Swift fixture-regeneration checks deselected**, at **89.88% coverage**. An earlier
run hit a 60-second Node subprocess timeout while reading files in the synced workspace;
the final full rerun passed without relaxing the test timeout. The Swift package separately
passed **73 tests**, including timing decoding, client measurement and older-server compatibility.
The iOS Simulator app build succeeded with signing disabled; no physical device or cloud API
was updated. Gateway tests passed **23 cases**. See [request timing](request-timing.md) for
stage boundaries and observed local model measurements, which are separate from scripted tests.

The real synthetic clarification flow for heart_rate, hrv_sdnn and hrv_rmssd over past 15 days
returned `insufficient_data`, `complete`, and a Step 32 generated answer describing missing
records. Three daily queries succeeded; none substituted a different metric. The initial
clarification took about 11.55 s and the final reply 33.61 s in this diagnostic run. Raw outputs
stay local-only. This proves the observed flow works, not that all model requests will be correct.

All **11 browser tests** passed, including real API timing disclosure for both answers and
clarification, and **44 repository policy tests** passed. Frontend ESLint and five JavaScript
rule tests passed using the locked dependencies in a temporary environment.

## One-command demo closeout (local, 2026-11-26)

The closeout regression passed **814 API tests**, with **7 optional-dependency skips**, at
**89.96% coverage**. Native Swift fixture contract tests ran successfully from the temporary
unsynced checkout. Gateway tests passed **31 cases**, browser tests **12**, JavaScript rules
**5**, and repository/script tests **51**. Ruff and ESLint checks passed for the changed code.

New credential tests create a synthetic account in `healthops_test`, expire or revoke its
token, and assert renewal keeps its user ID, frozen dates, private file mode and subsequent
idempotence. A valid token is reused; an identity/hash mismatch is rejected. Gateway tests
check opt-in local connection, synthetic identity, cross-origin/DNS-rebinding rejection and
missing-credential failure. The new browser test connects without typing a token, loads all
three charts and verifies browser storage remains empty. Tiny fake artifact tests validate
checksum rejection and idempotent model-bundle import without a model download.

The default `make web-demo` smoke uses real Ollama routing and the actual Step 32 Writer,
unlike scripted CI journeys. See [the closeout evidence](ms4-closeout.md) for its result and
remaining first-machine distribution and submission tasks. Other data/training service suites
and the full-extras Compose test runner were not rerun for this focused initializer/gateway
change. Cloud and physical-device validation were not performed.

Docker ignore rules now exclude nested `.local`, credentials, environments and coverage artifacts.
The original workspace contained an accidental nested local evaluation directory; its contents
were neither inspected nor used as fixtures.

## Milestone 5 coverage gate

All API/backend service configurations now enforce 70% line coverage, including both
`training/` and `writer_dpo/`; no module is excluded to reach the threshold. Historical
Milestone 4 counts above are retained as dated evidence. Current passing results and uncovered
functions are recorded in the [Milestone 5 coverage inventory](evidence/ms5-coverage-20261210.md).

On macOS, the training suite can abort when PyTorch and LightGBM load separate OpenMP
runtimes. Use the Linux test environment; do not suppress the duplicate-runtime error.
Tests that compare mirrored API/training source files need the repository layout preserved
inside the container (`/workspace/src/model-training` and `/workspace/src/api-service`).


### MS5 Compose test layout

The test image uses `APP_DIR=/workspace/src/api-service` while normal API images retain `/app`.
This preserves repository-relative paths used by frozen synthetic holdout manifests and
training/serving byte-parity tests. Compose mounts only the required public training source,
versioned data manifests, iOS source and knowledge corpus read-only. It does not mount `.env`,
local datasets, model weights or the private learning directory. Both synthetic and reconciliation
extras are installed in this test image.

Observed after the layout fix: 850 passed and six skipped in the Linux Compose suite. Skips
cover three Node-dependent debug-page tests, two macOS Swift regeneration tests and the optional
pandas training-parity test. Host/API and dedicated CI commands exercise those other paths;
the native Swift package separately passed 74 tests. Earlier Docker disk exhaustion and the
initial ten missing-layout failures are recorded as failures, not hidden by test exclusions.

## MS4 CPU-only bootstrap (2026-11-28)

The standard `make web-demo` uses `compose.web-demo-cpu.yml`. Native-host developer
inference remains available through `make web-demo-external`. The CPU path does not use
host Python packages or host Ollama. Its smoke runs inside the web container, checks the
synthetic identity and accepted reconciliation digest, then requires a real generated
Step 32 answer with evidence cards. CPU limits are explicit: 600 seconds per model call,
1200 seconds for the assistant and 1260 seconds for the gateway/smoke transport.

`tests/test_demo_artifacts.py` uses tiny artificial bytes: it verifies segmented assembly,
retry after interruption, offline reuse, corrupted-cache replacement, rejection of truncated,
oversized or corrupt responses, path confinement and publishing manifests after blobs.
It does not download real weights or imply that release URLs are publicly accessible.
`test_cpu_demo.py` checks the pinned model identities, private CPU service and volume contract.
Gateway tests verify invalid timeout rejection and preservation of the ordinary 150-second default.
The local run passed 211 API boundary tests, 48 narrative tests, 134 repository/script tests
and 53 gateway tests. Anonymous release download is still pending publication approval.

### Browser deadline regression (2026-11-28)

The CPU backend accepted long requests, but the browser still aborted after 155 seconds.
The earlier HTTP smoke bypassed this browser timer and did not catch the mismatch.
The gateway now exposes a server-derived `request_timeout_ms` in `/demo-config`, five seconds
beyond its upstream timeout; `app.js` uses the bounded value through `requestTimeoutMs`.
Ordinary deployments retain 155 seconds; the CPU entry uses 1265 seconds.
Gateway tests verify that metadata cannot override the server's chosen deadline.
The browser regression holds an answer, advances the browser clock by 200 seconds, confirms
the request is still waiting, and then verifies that the answer renders successfully.
The isolated suite passed 21 browser tests, 55 gateway tests and 6 JavaScript tests.
This clock test is synthetic timing, not an inference performance measurement.

A subsequent real Chromium question completed in 182.978 seconds, beyond the old
155-second cutoff, with a generated Step 32 answer and two evidence cards. The gateway
reported browser timeout 1265000 ms; no JavaScript errors were observed.
