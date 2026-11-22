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

The user-facing application is the native iOS app in
[`src/frontend-app/HealthOpsUploader/`](../src/frontend-app/HealthOpsUploader/README.md) (SwiftUI).
There is no web frontend: the data the product is about lives in HealthKit on the phone, which a
browser cannot read, so the client is the component that holds the HealthKit permission. The
Milestone 1 wireframe and the Milestone 2 Simulator screenshots are in
[app-mockup/](app-mockup/README.md); the three screens are unchanged since then.

![Wireframe of the three tabs](app-mockup/wireframe.svg)

Primary flow, as implemented (screen → what the app sends → what the server does):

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
  APP -- "HTTPS + bearer token" --> API
  TOOLS --> DB[(PostgreSQL 17 + pgvector)]
  CONN --> DB
  ASSIST -- "chat + tool calls" --> LLM[Ollama<br/>qwen3:8b, nomic-embed-text]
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
  clarification checkpoints, and the reference library chunks. Schema by Alembic migrations.
- **Ollama**: the local open-weight chat model and the embedding model. In the cloud this is a
  private GPU VM; locally it is the host machine.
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
| iOS client | Swift 5.9, SwiftUI, HealthKit (`HKAnchoredObjectQuery`), Keychain, XcodeGen | `src/frontend-app/HealthOpsUploader/` | `HealthOpsCore` is a HealthKit-free package (contract mirror, mapper, sync engine, API client) tested on macOS; the SwiftUI app depends on it. Pending-page-then-commit sync; stale-response protection in the Ask tab |
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg, httpx | `src/api-service/healthops/` | Routes handle auth and parameters only; `repository.py` owns transactions; `tools/queries.py` enforces user isolation and bounded reads; tool modules compute from explicit inputs. Replay-safe batches (source identity), atomic batch validation |
| Assistant | LangGraph state graph, Ollama `/api/chat` (or an OpenAI-compatible endpoint) | `healthops/assistant/` | Router → tool agent → verifier → optional writer. The model may only call registered tools; the server injects identity and confirmed scope; every claim is verified against server-built cards; fixed refusals; input and sensitive-output guards |
| Reconciliation model | PyTorch (CPU wheel), 14-day Transformer; LightGBM and a diffusion model as compared alternatives | `healthops/reconciliation/model.py`, `src/model-training/` | Serving architecture is state-dict compatible with training and tested for parity; checkpoint pinned by SHA-256 in `reconcile-model.json` and verified at build and at load; quantiles sorted and decoded server-side; red-flag warnings are server-owned text |
| Reference library | pgvector, `nomic-embed-text`, licence manifest | `healthops/knowledge/`, `knowledge/` | Quotation limits per source enforced in code |
| Storage | PostgreSQL 17 + pgvector in Docker (local) or Cloud SQL (cloud) | `docker-compose.yml`, `src/deployment/` | Migrations are the only schema path; the test suite migrates a dedicated `healthops_test` database |
| Data pipeline | pandas, pyarrow, scipy, PyYAML, Synthea (Java), DVC | `src/synthea-generator/`, `data-collector/`, `data-processor/`, `data-synthesizer/` | Immutable data versions with manifests (identical `versioning.py` in every container); provenance columns on every row; real datasets verified against publisher checksums |
| Training and ML workflow | PyTorch, LightGBM, Weights & Biases, Vertex AI custom jobs and Pipelines (KFP), Cloud Build, Artifact Registry, Secret Manager | `src/model-training/`, `src/ml-workflow/` | One image for local, Compose and Vertex; prepare → train per window (GPU) → compare; every run logs config, curves, metrics and the model artifact |
| Deployment | Docker Compose (local), Cloud Run + Cloud SQL + a GPU VM (cloud), Cloud Monitoring | `docker-compose.yml`, `src/deployment/` | IAM-protected service, private VPC, pinned secret versions, image by digest; dashboard and alert as JSON |
| Quality | uv, ruff, pytest, pytest-cov, GitHub Actions | `.github/workflows/ci.yml` | Locked installs, lint and format checks, unit + integration + system tests with coverage reports on every push |

## 4. Data flow

End to end, from a sample on the phone to an answer on the screen, and from the raw public
datasets to the checkpoint the API serves. Solid arrows are request-time flows, dashed arrows
are offline builds.

```mermaid
flowchart TB
  subgraph ingest[Ingestion]
    HK[(HealthKit samples)] -->|"SyncEngine.fetchPage, Mapper"| B[POST /v1/observations/batch<br/>canonical observations, ≤500]
    GH[Google Health API] -->|"connectors/google_health.py, OAuth"| B2[Connector sync<br/>per-type watermarks]
    OP[Operator: synthetic cohort<br/>healthops-import-synthetic] -->|"same batch path, ≤500 per batch"| B
    B -->|"repository.py: validate, replay-safe insert"| OBS[(observations<br/>PostgreSQL)]
    B2 --> OBS
  end
  subgraph compute[Deterministic computation]
    OBS -->|"tools/queries.py: one user, bounded window"| DS[daily summaries<br/>tools/daily_summary.py]
    DS --> AV[availability, period comparison]
    DS -->|"reconcile.py: 14-day window of readings"| FEAT[feature rows<br/>reconciliation/model.py]
    FEAT -->|"TransformerPredictor.predict (CPU)"| Q[q05 / q50 / q95, deviations,<br/>attribution, warnings]
  end
  subgraph answer[Assistant]
    DS & AV & Q -->|"ToolOutcome → evidence"| CARDS[Cards<br/>assistant/cards.py]
    CARDS -->|"claims verified against cards"| RESP[AskResponse<br/>answer, cards, status chips]
  end
  RESP --> UI[iOS Ask tab / debug page]
  DS --> UI2[iOS Overview charts]
  subgraph offline[Offline: data versions and training]
    SYN[synthea-generator] -.-> RAW[(raw-v1)]
    REAL[NetHealth, BIDSleep<br/>data-collector] -.-> RAW
    RAW -.->|data-processor| CAN[(canonical-v0.1)]
    CAN -.->|"data-synthesizer: calibrate, LLM context, device bias"| SYNV[(synthetic-v0.2)]
    SYNV -.->|"DVC remote = GCS bucket"| TR[model-training / ml-workflow on Vertex AI]
    TR -.->|"W&B run + transformer.pt, meta.json in the bucket"| CK[reconcile-model.json<br/>SHA-256 pins]
    CK -.->|"cloudbuild-reconcile.yaml: download, verify, bundle"| IMG[API image /app/models/reconcile]
  end
  IMG -.-> FEAT
```

Rules that hold on every edge: identity is the token's user, never a body field; a missing day
is reported as missing, never as zero; the model never receives the synthesizer's truth, only
readings; the API returns decimal text for values, and the phone displays without recomputing.

## 5. Sequence: a reconciliation question in the Ask tab

The primary flow, as the code runs it. File names are under `src/api-service/healthops/`
unless stated. This is the path exercised end to end by
`tests/test_system_user_journey.py` and `tests/test_integration_flow.py` (with a scripted model).

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant A as iOS app<br/>APIClient.swift
  participant M as main.py<br/>/v1/assistant/ask
  participant R as RoutedAssistant<br/>assistant/routed.py
  participant L as Ollama<br/>(qwen3:8b)
  participant G as Assistant graph<br/>assistant/orchestrator.py
  participant T as Toolbox + reconcile tool<br/>assistant/toolbox.py, tools/reconcile.py
  participant P as TransformerPredictor<br/>reconciliation/model.py
  participant D as PostgreSQL

  U->>A: "Which device is closer on my steps on 2026-09-30?"
  A->>M: POST /v1/assistant/ask {question, timezone, provider?}<br/>Authorization: Bearer token (130 s client timeout)
  M->>D: current_user(token) in a short-lived session (worker thread)
  M->>M: per-user rate limiter (429 + Retry-After if exceeded)
  M->>R: RoutedAssistant.ask(request, user_id)
  R->>R: resolve(timezone, today) → time semantics
  opt conversation_id present (clarification reply)
    R->>D: ConversationStore.load(id, user, version) → saved messages, scope
  end
  R->>R: intake_issue(each user message) → fixed refusal if an attack pattern matches
  R->>L: route(): complete(ROUTER_PROMPT + messages, [route_request])
  L-->>R: route_request{decision, task, metrics, time_phrase, …}
  R->>R: grounded_metric / resolve_window: only what the user wrote counts
  alt metrics or window not grounded, or rounds ≥ 3
    R->>D: ConversationStore.save(pending=True) → id, version
    R-->>A: 200 status needs_clarification + clarification form
  else unsupported
    R-->>A: 200 status refused, fixed refusal text
  else ready (device_reconciliation, steps, one day)
    R->>G: Assistant.ask(messages, confirmed scope)
    G->>L: model node: complete(messages, active tools)
    L-->>G: tool call reconcile_devices{metric: steps, date}
    G->>T: tools node: Toolbox.execute(user_id, call, scope)
    T->>T: validate params, confirmed scope and identity enforced
    T->>D: worker thread, own session: daily summaries of both providers over the 14-day window
    T->>P: predict(days, readings, first_day, metric)
    P-->>T: q05 ≤ q50 ≤ q95 in data units
    T-->>G: ReconcileResult: estimate, interval, readings, deviations, attribution, warnings (single_device, …)
    G->>L: model node: evidence card e1 in context
    L-->>G: tool call state_findings["value_on_date e1 2026-09-30"]
    G->>G: verify node: build_cards, verify_claim per finding, coverage of the confirmed scope
    opt writer enabled (narrative_enabled)
      G->>L: writer draft, check_draft, at most one editor pass
      G->>G: finalize_draft: sensitive-output gate, server-owned qualifications, formatting
    end
    G-->>R: AskResponse{status answered, explanation_status verified, answer, cards, claims, tool_calls}
    R-->>M: AskResponse
    M-->>A: 200 JSON
  end
  A->>U: answer, status chips, reconciliation card with the red-flag sentence when a warning applies
  note over G,L: Model unreachable → ModelConnectionError → 200 with status model_error (never a 5xx)
```

What the sequence guarantees: the model chooses tools and words but never dates, identity or
numbers; the server resolves time, enforces scope, runs the tool with the caller's identity,
computes the estimate, and verifies each claim against the card before the answer is returned.

### Sequence: HealthKit sync (the upload flow)

Implemented in `Sources/HealthOpsCore/SyncEngine.swift`; the same batch endpoint is used by the
operator's synthetic import and by the test suites.

```mermaid
sequenceDiagram
  autonumber
  participant A as SyncEngine (iOS)
  participant H as HealthKit
  participant S as SyncState store (phone)
  participant M as POST /v1/observations/batch
  participant D as PostgreSQL
  loop one page at a time, until the query returns nothing new
    A->>H: fetchPage(after: committedAnchor, limit: 200)
    H-->>A: samples + candidate anchor
    A->>A: encode(): consent filter, history start, Mapper → canonical observations
    A->>S: save pending page {payload, candidateAnchor}
    A->>M: upload(payload) with bearer token and X-HealthOps-Data-Kind
    M->>D: validate batch atomically, insert new source identities, count duplicates, reject conflicts
    M-->>A: {received, inserted, duplicates}
    A->>S: commit anchor, clear pending, add counts
  end
  note over A,S: any failure leaves the pending page in place for an exact replay
```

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

- **One command**: `cp .env.example .env` once, then `make app` builds and starts PostgreSQL,
  the migration step and the API, and waits for `http://127.0.0.1:8000/health/ready`. `make all`
  also restores the data versions and ingests the reference library. No further manual
  configuration is needed; the assistant uses the host's Ollama by default.
- **Local URLs**: API `http://127.0.0.1:8000` (`/docs`, `/debug/assistant`); PostgreSQL on
  `127.0.0.1:5432`; the iOS app in the Simulator connects to the same API over loopback.
- **Containerised**: the API, database, migrations, test runner, RAG ingest, the four data
  containers and the training container are all in `docker-compose.yml`. The iOS app is not a
  container by nature; it is built by Xcode (see the frontend README) and talks to the
  containerised API. The browser-reachable surface is the API's OpenAPI page and the local
  assistant debug page, not a separate frontend service.
- **Cloud**: the same API image already runs on Cloud Run against Cloud SQL
  ([deployment README](../src/deployment/cloud-run/README.md)); Milestone 5 adds deploy-on-merge.
