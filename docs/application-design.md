# Application design document (Milestone 4)

This document describes the application as it is implemented on the `milestone4` branch: the
user interface and its primary flow, the solution and technical architecture, how data moves
through the system, the runtime sequence of the main user flow, the API contract, and how the
code is organised. Every diagram below was drawn from the current code, with file and function
names given so each step can be checked. Earlier design records it builds on:
[architecture.md](architecture.md) (service boundaries and why), [api-contract.md](api-contract.md)
(every endpoint, field and rule), [app-mockup/README.md](app-mockup/README.md) (wireframe and
Simulator screenshots), [reconciliation.md](reconciliation.md) (the served model's tool) and the
[runtime diagram](diagrams/runtime-architecture.svg).

## 1. User interface and primary flow

The MS4 submission entry point is the containerized browser demo. The native SwiftUI app in
[`src/frontend-app/HealthOpsUploader/`](../src/frontend-app/HealthOpsUploader/README.md) remains
the companion interface for consented HealthKit upload and native UI development.
The iOS client holds the HealthKit permission. A separate
[browser demo](../src/web-frontend/README.md) reads initialized synthetic history through the
same API contracts; it does not access HealthKit. Its Overview and Ask screens, with automatic demo initialization, cover
charts, clarification, evidence disclosure, connection, and error states. Run `make web-demo`
and open <http://127.0.0.1:3000> for the local interactive design. Figma export is not complete.
The Milestone 1 wireframe and the Milestone 2 Simulator screenshots are in
[app-mockup/](app-mockup/README.md); the three screens are the same, and the wireframe below was
redrawn from a recording of the app so the Ask tab shows the clarification form and the
evidence cards as they are implemented.

![Wireframe of the three tabs](app-mockup/wireframe.svg)

Native iOS companion flow (the browser acceptance flow is shown below):

| Step | Screen | App | Server |
|---|---|---|---|
| 1 | Setup: token | Stores the operator-issued bearer token in the Keychain; `GET /v1/me` | Resolves the token to one account; every later request uses that identity |
| 2 | Setup: HealthKit | Requests read access; the user chooses which metrics to share (consent) | nothing |
| 3 | Setup: sync | `SyncEngine` reads anchored pages of at most 200 samples, maps them to the canonical contract, persists the page as pending, `POST /v1/observations/batch` with `X-HealthOps-Data-Kind`, commits the anchor only after a 200 | Validates, deduplicates replays, rejects conflicting values, stores observations under the token's user |
| 4 | Overview | `GET /v1/tools/daily-summary` per metric | One value per local day and provider, computed in SQL; a missing day stays a gap |
| 5 | Ask | `POST /v1/assistant/ask` with the question, timezone and optional channel; answers a clarification by resending the server's conversation id and version | Routes, confirms scope, runs tools under the token's identity, verifies every claim, returns answer, cards and status chips (section 4) |

For reviewers without an iPhone or the Simulator, the API also serves a same-origin local page
at `http://127.0.0.1:8000/debug/assistant` (`healthops/assistant/debug_page.html`): a token
field, a question field and the rendered answer with its cards, calling the same
`POST /v1/assistant/ask`. It is a verification page, not a product UI, and is not served on the
public edge. The interactive OpenAPI page is at `http://127.0.0.1:8000/docs`.

### Browser acceptance flow

With Vertex credentials configured, run `HEALTHOPS_VERTEX_PROJECT=your-project make web-demo`.
Open <http://localhost:3000>. Overview displays synthetic wearable history. Ask accepts
questions and workout or meal reports. Workouts & meals shows the selected day's
entries and associated body regions. On the public demo, the gateway sets an
HTTP-only visitor cookie. Journal rows are stored in PostgreSQL under a visitor scope.

```mermaid
sequenceDiagram
    actor User
    participant Web as Browser and gateway
    participant API as FastAPI
    participant LLM as Vertex Gemini
    participant DB as PostgreSQL
    User->>Web: Enter the demo and describe a workout
    Web->>API: Authenticated question with visitor scope
    API->>LLM: Identify journal intent and extract reported facts
    LLM-->>API: Structured activity and date proposal
    API->>DB: Validate and save scoped journal entries
    API-->>Web: Receipt
    User->>Web: Open Workouts and meals for that day
    Web->>API: Read events for the visitor and day
    API->>DB: Select the visitor's entries
    API-->>Web: Entries and body region identifiers
    Web-->>User: Highlight regions and show entries
```

For wearable questions, the API validates the proposed scope before tool execution.
Known summaries and routine paired metrics take deterministic paths. Supported
conditional questions can use Deep Agents to decide the next step from intermediate
evidence. The gateway returns the resulting answer and cards. See the
[GKE acceptance record](evidence/gke-vertex-20261202.md) for the observed visitor
and question flows.

The earlier wireframe/Simulator screenshots remain design history. Current browser evidence
and acceptance boundaries are indexed in [the MS4 closeout checklist](ms4-closeout.md).

## 2. Solution architecture

```mermaid
flowchart LR
  subgraph phone[iPhone]
    HK[(HealthKit)] --> APP[iOS app<br/>SwiftUI, HealthOpsCore]
  end
  subgraph service[api-service, one FastAPI process]
    API[Routes<br/>main.py] --> TOOLS[Deterministic tools<br/>tools/]
    API --> ASSIST[Assistant graph<br/>assistant/]
    ASSIST --> TOOLS
    TOOLS --> PRED[Transformer predictor<br/>reconciliation/model.py, CPU]
    API --> CONN[Google Health connector<br/>connectors/]
  end
  WEB[Browser + FastAPI gateway] -- "Synthetic demo instance" --> API
  APP -- "HTTPS + bearer token" --> API
  TOOLS --> DB[(PostgreSQL 17 + pgvector)]
  CONN --> DB
  ASSIST -- "synthetic browser intake and routing" --> LLM[Vertex Gemini]
  ASSIST -. "legacy self-hosted profile" .-> SELF[Ollama]
  CONN -- OAuth --> GH[Google Health API]
  subgraph offline[Offline: data and training]
    PIPE[synthea-generator → data-collector →<br/>data-processor → data-synthesizer] --> DVC[(Data versions<br/>DVC, GCS bucket)]
    DVC --> TRAIN[model-training on Vertex AI<br/>ml-workflow pipeline]
    TRAIN --> CKPT[transformer.pt + meta.json<br/>checksum-pinned]
  end
  CKPT -. "bundled at image build" .-> PRED
```

Components and responsibilities:

- **iOS app**: consented HealthKit upload with replay-safe incremental sync, the Overview charts
  and the Ask tab. It never sees a Google token and never computes statistics itself.
- **api-service**: ingestion, deterministic tools, the assistant, the reconciliation tool, the
  Google Health connector and the operator CLI. Identity always comes from the bearer token.
- **PostgreSQL 17 + pgvector**: observations, users and tokens, Google connections,
  clarification checkpoints, visitor-scoped journal entries, and reference library chunks. Schema by Alembic migrations.
- **Vertex Gemini** handles chat for the synthetic demo. Earlier self-hosted experiments
  used Ollama. The optional vector library still needs its own embedding endpoint.
- **Transformer predictor**: the trained 14-day model, loaded once per process from a
  checksum-pinned checkpoint and run on CPU inside the API.
- **Data pipeline and training** (offline, containerised): four data containers build versioned
  datasets; training and the Vertex AI pipeline read them from the bucket and write the
  checkpoint back. Nothing in this group runs at request time.
- **CI**: GitHub Actions runs lint, build, unit, integration and system tests with coverage on
  every push and pull request ([testing.md](testing.md)).

## 3. Technical architecture

| Layer | Technology | Where | Design patterns and rules |
|---|---|---|---|
| Browser demo | HTML/CSS/ES modules, FastAPI, httpx | `src/web-frontend/` | Static UI and allowlisted same-origin proxy; synthetic-only identity check; tab-memory token; no database or model ownership |
| iOS client | Swift 5.9, SwiftUI, HealthKit (`HKAnchoredObjectQuery`), Keychain, XcodeGen | `src/frontend-app/HealthOpsUploader/` | `HealthOpsCore` is a HealthKit-free package (contract mirror, mapper, sync engine, API client) tested on macOS; the SwiftUI app depends on it. Pending-page-then-commit sync; stale-response protection in the Ask tab |
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg, httpx | `src/api-service/healthops/` | Routes handle auth and parameters only; `repository.py` owns transactions; `tools/queries.py` enforces user isolation and bounded reads; tool modules compute from explicit inputs. Replay-safe batches (source identity), atomic batch validation |
| Assistant | Vertex Gemini, LangGraph, Deep Agents and deterministic tools | `healthops/assistant/` | Router → tool agent → verifier → optional writer. The model may only call registered tools; the server injects identity and confirmed scope; every claim is verified against server-built cards; fixed refusals; input and sensitive-output guards |
| Reconciliation model | PyTorch (CPU wheel), 14-day Transformer; LightGBM and a diffusion model as compared alternatives | `healthops/reconciliation/model.py`, `src/model-training/` | Serving architecture is state-dict compatible with training and tested for parity; checkpoint pinned by SHA-256 in `reconcile-model.json` and verified at build and at load; quantiles sorted and decoded server-side; red-flag warnings are server-owned text |
| Reference library | pgvector, `nomic-embed-text`, licence manifest | `healthops/knowledge/`, `knowledge/` | Quotation limits per source enforced in code |
| Storage | PostgreSQL 17 + pgvector in Docker (local) or Cloud SQL (cloud) | `docker-compose.yml`, `src/deployment/` | Migrations are the only schema path; the test suite migrates a dedicated `healthops_test` database |
| Data pipeline | pandas, pyarrow, scipy, PyYAML, Synthea (Java), DVC | `src/synthea-generator/`, `data-collector/`, `data-processor/`, `data-synthesizer/` | Immutable data versions with manifests (identical `versioning.py` in every container); provenance columns on every row; real datasets verified against publisher checksums |
| Training and ML workflow | PyTorch, LightGBM, Weights & Biases, Vertex AI custom jobs and Pipelines (KFP), Cloud Build, Artifact Registry, Secret Manager | `src/model-training/`, `src/ml-workflow/` | One image for local, Compose and Vertex; prepare → train per window (GPU) → compare; every run logs config, curves, metrics and the model artifact |
| Deployment | Docker Compose (local), Cloud Run + Cloud SQL + a GPU VM (cloud), Cloud Monitoring | `docker-compose.yml`, `src/deployment/` | IAM-protected service, private VPC, pinned secret versions, image by digest; dashboard and alert as JSON |
| Quality | uv, ruff, pytest, pytest-cov, GitHub Actions | `.github/workflows/ci.yml` | Locked installs, lint and format checks, unit + integration + system tests with coverage reports on every push |

## 4. Data flow

Two flows: what happens at request time (left to right, from a sample on the phone to an
answer on the screen) and what happens offline to produce the checkpoint the API serves. Each
edge is named by the code that implements it in the table below the diagram.

### 4a. Request time

```mermaid
flowchart LR
  subgraph IN[1 Ingestion]
    direction TB
    HK[(HealthKit)] --> SYNC[iOS SyncEngine<br/>pages of 200]
    GH[Google Health API] --> CONN[Connector sync]
    OPS[Operator<br/>synthetic import]
  end
  subgraph ST[2 Storage and deterministic tools]
    direction TB
    DB[(PostgreSQL)] --> SUM[Daily summaries<br/>per day and provider]
    SUM --> TOOLS[Availability<br/>Period comparison]
    SUM --> REC[Reconcile<br/>14-day window]
  end
  subgraph MD[3 Model]
    direction TB
    PRED[Transformer, CPU<br/>pinned checkpoint] --> EST[Estimate, interval<br/>attribution, warnings]
  end
  subgraph OUT[4 Answer]
    direction TB
    CARDS[Evidence cards] --> ANS[AskResponse<br/>answer, cards, claims]
    CHART[Overview charts]
  end
  IN -->|"a: POST batch, bearer token"| ST
  ST -->|"b: readings of both devices"| MD
  MD -->|"c: ReconcileResult"| OUT
  ST -->|"d: tool results"| OUT
```

| Edge | In the code |
|---|---|
| 1 | `HKAnchoredObjectQuery` pages of 200 samples; consent filter and `Mapper` to the canonical contract (`SyncEngine.swift`). `connectors/google_health.py` syncs Fitbit-platform points with per-type watermarks. The operator's `healthops-import-synthetic` uses the same batch path |
| a | `POST /v1/observations/batch`, 1–500 canonical observations, bearer token and `X-HealthOps-Data-Kind`; `repository.py` validates the batch atomically, counts replays as duplicates, rejects a conflicting value, and stores rows under the token's user |
| 2 | `tools/queries.py` (one user, bounded window) → `tools/daily_summary.py`: one value per local day and provider, a missing day stays missing; `availability.py` and `period_comparison.py` reduce the same summaries; `tools/reconcile.py` collects both providers' readings over the 14 days ending on the requested day |
| b, 3 | `reconciliation/model.py`: feature rows in training order, `TransformerPredictor.predict` on CPU from the checksum-pinned checkpoint; quantiles sorted and decoded to data units; deviations, attribution and the red-flag warnings are computed server-side |
| c, d, 4 | `assistant/cards.py` turns every tool result into a card with an evidence id; claims are verified against the cards; `AskResponse` carries answer, cards, claims and status chips. The Overview tab draws the daily summaries directly; the phone never recomputes |

### 4b. Offline: data versions and training

Earlier experiments used synthetic-v0.2. The classroom reconciliation model comes from the [synthetic-v0.3 training run](evidence/retrain-synthetic-v0.3-20261129.md).

```mermaid
flowchart LR
  subgraph DATA[1 Data versions, DVC in the bucket]
    direction TB
    SRC[Synthea patients<br/>NetHealth, BIDSleep] --> RAW[(raw-v1)]
    RAW --> CAN[(canonical-v0.1)]
    CAN --> SV[(synthetic-v0.3)]
  end
  subgraph TRAIN[2 Training on Vertex AI]
    direction TB
    JOB[Custom job or pipeline<br/>prepare, train, compare] --> WB[W&B run<br/>metrics, artifact]
    JOB --> CK[transformer.pt<br/>meta.json in the bucket]
  end
  subgraph SERVE[3 Serving]
    direction TB
    PIN[demo-artifacts.json<br/>v0.3 bundle checksums] --> IMG[Classroom API image<br/>/app/models/reconciliation]
    IMG --> PRED[Transformer, CPU<br/>at request time]
  end
  DATA -.->|"e: plain copies read at /gcs"| TRAIN
  TRAIN -.->|"f: chosen run"| SERVE
```

| Edge | In the code |
|---|---|
| 1 | `synthea-generator` (pinned Synthea JAR) and `data-collector` (publisher checksums) form the immutable `raw-v1`; `data-processor` maps to the canonical schema with provenance; `data-synthesizer` calibrates on the real data, writes LLM life-event context (cached) and two device models with the literature-based bias layer. Every version has a manifest and is immutable (`versioning.py`, identical in all four containers) |
| e, 2 | DVC remote and plain copies in the team bucket; `make train-vertex` (one custom job) and `make pipeline` (prepare → train per window on L4 → compare) read from `/gcs/<bucket>`, log config, curves, metrics and the saved model to W&B, and write results back to the bucket |
| f, 3 | The [classroom artifact lock](../src/api-service/healthops/demo-artifacts.json) pins the four reconciliation files from release `reconciliation-v0.3-models-v1`. The API image bundles the verified files. A [public classroom probe](evidence/model-replacement-cloud-20261203.md#public-classroom-verification) confirmed the served model version. |

Rules that hold on every edge: identity is the token's user, never a body field; a missing day
is reported as missing, never as zero; the model never receives the synthesizer's truth, only
readings; values travel as decimal text and the phone displays them unchanged.

## 5. Sequence: a reconciliation question in the Ask tab

The primary flow, as the code runs it, split into two diagrams so each stays readable
(GitHub scales a diagram to the page width). File names are under
`src/api-service/healthops/`. The numbered table after each diagram gives the function behind
every step. This is the path exercised end to end by `tests/test_system_user_journey.py` and
`tests/test_integration_flow.py` (with a scripted model).

### 5a. From the question to a routing decision

```mermaid
sequenceDiagram
  autonumber
  participant App as iOS app
  participant API as main.py
  participant Router as routed.py
  participant LLM as Chat adapter
  participant DB as PostgreSQL
  App->>API: POST /v1/assistant/ask
  API->>DB: resolve token to user
  API->>API: rate limit per user
  API->>Router: ask(request, user_id)
  Router->>Router: time semantics, intake guard
  opt clarification reply
    Router->>DB: load conversation checkpoint
  end
  Router->>LLM: router prompt + messages
  LLM-->>Router: route_request decision
  Router->>Router: ground metrics and dates in the user's words
  alt not grounded
    Router->>DB: save checkpoint (pending)
    Router-->>App: 200 needs_clarification + form
  else unsupported
    Router-->>App: 200 refused (fixed text)
  else ready
    Router->>Router: continue in 5b
  end
```

| Step | In the code |
|---|---|
| 1 | `APIClient.swift` sends the question, timezone and optional channel with `Authorization: Bearer`; 130 s client timeout |
| 2 | `main.py` `assistant_ask`: `current_user(session, credentials)` in a worker thread with a short-lived session |
| 3 | `RateLimiter.allow(user_id)`; 429 with `Retry-After` when exceeded |
| 4–5 | `RoutedAssistant.ask` (`routed.py`): `resolve(timezone, today)` builds the time semantics; `intake_issue()` on every user message returns a fixed refusal for attack patterns before any model call |
| 6 | With `conversation_id` and `conversation_version`: `ConversationStore.load` (PostgreSQL); mismatched timezone, provider or today → 409 |
| 7–8 | `route()` (`routing.py`): one model call with `ROUTER_PROMPT` and the `route_request` tool; the reply is validated as `RouterArguments` |
| 9 | `grounded_metric`, `grounded_reconciliation_sleep`, `resolve_window`: a metric or date counts only when it appears in the user's own text; the router's proposal is not confirmation |
| 10–11 | `ConversationStore.save(pending=True)` and `clarification_form(spec)`; after three rounds the reply asks for explicit dates and metrics instead |
| 12 | `REFUSAL_TEXT[reason]`; a multi-day reconciliation request gets the single-day explanation |
| 13 | A ready `device_reconciliation` request with one grounded metric and one day proceeds to the assistant graph |

### 5b. Execution: tool, model estimate, verification, answer

```mermaid
sequenceDiagram
  autonumber
  participant Router as routed.py
  participant Graph as orchestrator.py
  participant LLM as Chat adapter
  participant Tools as toolbox.py + reconcile.py
  participant Model as Transformer (CPU)
  participant DB as PostgreSQL
  Router->>Graph: Assistant.ask(messages, scope)
  Graph->>LLM: messages + tool schemas
  LLM-->>Graph: call reconcile_devices(steps, date)
  Graph->>Tools: execute with user_id and scope
  Tools->>DB: daily summaries, 14-day window
  Tools->>Model: predict(days, readings)
  Model-->>Tools: q05, q50, q95
  Tools-->>Graph: ReconcileResult + warnings
  Graph->>LLM: evidence card e1
  LLM-->>Graph: state_findings(value_on_date e1 date)
  Graph->>Graph: verify claims against cards, check coverage
  opt writer enabled
    Graph->>LLM: draft, one editor pass
    Graph->>Graph: final gate and formatting
  end
  Graph-->>Router: AskResponse (answered, verified)
  note over Graph,LLM: model unreachable → 200 with status model_error
```

| Step | In the code |
|---|---|
| 1 | `Assistant.ask` runs the LangGraph state graph `model → tools → verify → narrate` (`orchestrator.py`) |
| 2–3 | `model_node`: `compact_messages`, context-budget check, `model.complete(messages, active_tools)`; the model may only return registered tool calls |
| 4 | `tools_node` → `Toolbox.execute(user_id, call, scope)`: validates the arguments, enforces the confirmed scope and the token's identity, counts the call budget |
| 5 | `reconcile_tool` (`tools/reconcile.py`) reads both providers' daily summaries for the window ending on the requested day, in a worker thread with its own session (`tools/queries.py`) |
| 6–7 | `TransformerPredictor.predict` (`reconciliation/model.py`): feature rows in training order, one forward pass on CPU, quantiles sorted and decoded to data units |
| 8 | `reconcile_from_summaries`: estimate, interval, each reading's deviation, attribution, and the warnings (`history_short`, `sparse_window`, `single_device`, `wide_interval`, …) with server-owned sentences |
| 9–10 | The tool result becomes evidence card `e1`; the model submits findings such as `value_on_date e1 2026-09-30` |
| 11 | `verify_node`: `build_cards`, `verify_claim` for every finding, `coverage` of the confirmed scope; `explanation_status` is `verified` only when every claim is valid and the scope is covered, otherwise the fixed fallback text is used |
| 12–13 | `narrate_node` (only with `narrative_enabled`): writer draft, `check_draft`, at most one editor pass, `finalize_draft` with the sensitive-output gate, server-owned qualifications and deterministic formatting |
| 14 | `_response`: `AskResponse` with `status`, `explanation_status`, `answer`, `cards`, `claims`, `tool_calls`, `coverage`; `main.py` returns it as 200 JSON and the app renders the answer, the chips and the reconciliation card with its red-flag sentence when a warning applies |

What the sequence guarantees: the model chooses tools and words but never dates, identity or
numbers; the server resolves time, enforces scope, runs the tool with the caller's identity,
computes the estimate, and verifies each claim against the card before the answer is returned.
A `ModelConnectionError` at any model call ends the run with status `model_error`, never a 5xx.

### 5c. HealthKit sync (the upload flow)

Implemented in `Sources/HealthOpsCore/SyncEngine.swift`; the same batch endpoint is used by the
operator's synthetic import and by the test suites.

```mermaid
sequenceDiagram
  autonumber
  participant Sync as SyncEngine
  participant HK as HealthKit
  participant Store as SyncState store
  participant API as /v1/observations/batch
  participant DB as PostgreSQL
  loop one page at a time
    Sync->>HK: fetchPage(after anchor, limit 200)
    HK-->>Sync: samples, candidate anchor
    Sync->>Sync: consent filter, map to canonical
    Sync->>Store: save pending page
    Sync->>API: upload (bearer token, data kind)
    API->>DB: validate atomically, insert, count duplicates
    API-->>Sync: received, inserted, duplicates
    Sync->>Store: commit anchor, clear pending
  end
  note over Sync,Store: a failure keeps the pending page for an exact replay
```

| Step | In the code |
|---|---|
| 1–2 | `HKAnchoredObjectQuery` through `SampleSource.fetchPage(after:limit:)`, page size 200 (the server accepts 1–500) |
| 3 | `encode()`: consent filter per metric, history start, `Mapper` to the canonical contract; unmappable samples are counted, never sent |
| 4 | `SyncState.pending = {payload, candidateAnchor}` persisted before the request |
| 5 | `APIClient.upload`: `POST /v1/observations/batch` with `Authorization: Bearer` and `X-HealthOps-Data-Kind` |
| 6–7 | `repository.py`: the whole batch is validated, new source identities are inserted, replays are counted as duplicates, a different value for a known identity rejects the batch (409) |
| 8 | Only after a 200 does the engine commit the anchor, clear the pending page and add the counts to the report |

## 6. API contract summary

Full definitions, field tables and rules: [api-contract.md](api-contract.md); live schema:
`http://127.0.0.1:8000/docs` and `/openapi.json`. Every `/v1` route needs `Authorization: Bearer`;
identity is the token's user. In a `synthetic` or `personal` environment uploads must declare
`X-HealthOps-Data-Kind` to match.

| Method and route | Request | Response | Errors |
|---|---|---|---|
| `GET /health/live`, `GET /health/ready` | none | `{status}`; ready checks the database | 503 when the database is unreachable |
| `GET /v1/me` | token | `{id, display_name, data_mode}` | 401 |
| `POST /v1/observations/batch` | `{observations: [1–500 canonical observations]}` | `{received, inserted, duplicates}` | 401, 403 (data kind), 409 (conflicting value), 422 |
| `GET /v1/observations` | `start, end, metric, provider, limit ≤ 200, offset` | `{items: [observation + id, ingested_at], next_offset}` | 401, 422 |
| `DELETE /v1/observations/{id}` | id | 204 | 401, 404 |
| `GET /v1/tools/availability` | `timezone, start_date, end_date` (≤ 366 days) | `{window, series[], notes}` | 401, 422 |
| `GET /v1/tools/daily-summary` | `metric, timezone, start_date, end_date (≤ 93 days), provider?` | `{metric, unit, window, record_count, providers[{provider, days[{date, sample_mean, daily_total, …}]}], warnings, definitions}` | 401, 422 |
| `GET /v1/tools/period-comparison` | `metric, timezone, baseline_start/end, current_start/end` | difference of two daily summaries | 401, 422 |
| `GET /v1/tools/reconcile` | `metric ∈ {sleep_duration, steps, resting_heart_rate}, date, timezone` | `{q05, q50, q95, interval_level, providers[{provider, value, deviation}], attribution, window_days, history_days, window_days_with_any/both, model_version, data_version, artifact_sha256, warnings, definitions}` | 401, 422, 503 when no model is configured |
| `POST /v1/assistant/ask` | `{question, timezone, provider?, conversation_id?, conversation_version?, cancel?, today? (evaluation only)}` | `AskResponse`: `status` (answered, insufficient_data, needs_clarification, refused, model_error, …), `explanation_status` (verified, unverified, …), `answer`, `cards`, `claims`, `tool_calls`, `coverage`, `clarification?`, `conversation_id/version?` | 401, 409 (conversation conflict), 422, 429 (Retry-After), 503 when no model endpoint is configured; a stopped model server is `200` + `model_error` |
| `POST /v1/connections/google-health/session`, `GET /v1/connections/google-health`, `POST …/sync`, `DELETE …`, `DELETE …/data` | start the OAuth session, read the connection status, sync on demand (1–90 days), disconnect, delete synced data | session URL, `ConnectionStatus`, `SyncReport` (per-type counts), disconnect and delete results | 401, 503 when the connector is not configured |

## 7. Code organisation

The repository separates frontend, backend and data-science code by folder; each `src/<service>/`
is one container (or, for the iOS app, one Xcode project) with its own dependencies and tests.

```text
src/web-frontend/                    Browser: FastAPI gateway, static UI, unit/browser tests
src/frontend-app/HealthOpsUploader/   Frontend: Swift package (HealthOpsCore) + SwiftUI app + tests
src/api-service/                      Backend: FastAPI routes, tools, assistant, reconciliation,
  healthops/                            connectors, knowledge, CLI; migrations/; tests/ (unit,
  migrations/  tests/  eval/            integration, system); eval sets and examples
src/synthea-generator/  src/data-collector/  src/data-processor/  src/data-synthesizer/
                                      Data science: the data pipeline, one container per stage
src/model-training/                   Data science: three models, evaluation, W&B, the Vertex job;
                                        writer_dpo/ is the experimental writer fine-tuning toolchain
src/ml-workflow/                      Data science: the Vertex AI pipeline definition and submit
src/deployment/                       Cloud Run, Cloud SQL and model VM files; monitoring as JSON
configs/  data/  knowledge/           Generator configuration; data manifests and DVC pointers; RAG manifest
docs/                                 This document, API contract, architecture, evidence, screenshots
.github/workflows/ci.yml              Lint, build, test and coverage on every push and pull request
docker-compose.yml  Makefile          One stack: make app (application), make run (data), make rag,
                                        make train-smoke; profile test runs the suite in Docker
```

Conventions: public files are English; the four data containers keep identical copies of
`versioning.py` (and `schema.py` where used) checked by a parity test; three assistant modules
mirrored into `model-training/writer_dpo/` are checked byte for byte; secrets, `.local/` and
`.env` never enter Git (`scripts/check_public_content.py`, run in CI).

## 8. Deployment readiness (what Milestone 4 asks for)

- **Browser command**: `HEALTHOPS_VERTEX_PROJECT=your-project make web-demo` starts the
  isolated database, applies migrations, initializes the synthetic account, and waits
  for the API and gateway. Prerequisites are Docker Compose and Application Default
  Credentials with access to the selected Vertex model. A browser question exercises
  the model. The [cloud verification record](evidence/gke-vertex-20261202.md) includes
  the local Compose result.
- **Local URLs**: browser `http://127.0.0.1:3000`; synthetic API `http://127.0.0.1:8001/docs`.
  `make app` separately starts the original API on port 8000 and is not the browser entry point.
  The demo database has no published host port.
- **Containerised**: the API, database, migrations, test runner, RAG ingest, the four data
  containers and the training container are all in `docker-compose.yml`. The iOS app is not a
  container by nature; it is built by Xcode (see the frontend README) and talks to the
  containerised API. The browser demo is a separate FastAPI container in the `web-demo`
  profile: browser -> gateway -> existing API image -> isolated PostgreSQL. The API alone
  calls the shared model endpoint. `demo-init` initializes a rolling 30-day synthetic window
  before the frontend starts. On access, an authenticated, synthetic-only refresh atomically
  advances the managed records to today; plots, suggestions and evidence use those stored dates. Only the opt-in, loopback-bound
  gateway reads the local credential file; it is never mounted under static assets. See the [service README](../src/web-frontend/README.md).
- **Cloud**: the same API image already runs on Cloud Run against Cloud SQL
  ([deployment README](../src/deployment/cloud-run/README.md)); Milestone 5 adds deploy-on-merge.
