# HealthOps browser demo

A local browser client for a synthetic account: daily activity and sleep charts, questions,
explicit clarification, and expandable evidence cards. The iOS client remains responsible for
HealthKit uploads. This service serves static HTML/CSS/JavaScript through FastAPI and forwards
an allowlist of authenticated API operations; it owns no health database or model.

## Start and explore

Install Docker Compose v2.24.4 or later, authorize Google Application Default Credentials
for a Vertex-enabled project, and run the following from the repository root.

```sh
HEALTHOPS_VERTEX_PROJECT=your-project make web-demo
```

Open http://localhost:3000. The API is at http://localhost:8001. The synthetic demo uses
Gemini for chat and can run without a local chat model. Try recording a workout or meal,
then open Workouts & meals and select its date. The rolling demo includes device readings.
The local profile mounts the ADC file read-only in the API container. Use workload identity
on GKE. The local Vertex API image downloads the checksum-pinned reconciliation bundle
from the project Release during its first build and runs the trained estimator on CPU.
In Ask, select All sources and try the device reconciliation example to see yesterday’s
readings and the estimate when data is available. Project vector retrieval requires a
separately installed corpus.
The historical CPU comparison entry is `make web-demo-cpu`.

## Service boundaries

| Component | Ownership |
|---|---|
| Browser + `web/main.py` | Rendering and transient UI state; fixed same-origin gateway |
| `demo-api` | Existing API image: authentication, tools, assistant, verification, cards |
| `demo-db` | Dedicated `healthops_web_demo` PostgreSQL database and volume |
| `demo-migrate` | Existing Alembic revisions against this dedicated database |
| `demo-init` | Operator-only account creation and synthetic upload through the existing API |
| Historical CPU profile only · `demo-artifacts` | Existing API image runs pinned downloads into dedicated model volumes |
| Historical CPU profile only · `demo-ollama` | CPU-only base and Step 32 serving, no published host port |

The browser calls `/api/v1/me`, `/api/v1/tools/daily-summary`, and `/api/v1/assistant/ask`.
Workouts & meals reads the current visitor's entries and calendar via
`/api/v1/journal/events` and `/api/v1/journal/days`. Add entries in Assistant. Its Undo
removes the remaining entries from that submission, including any that have been edited.
After a reload, open Workouts & meals in the same browser profile and select the date.
Edit or confirm deletion of one entry via PUT or DELETE on `/api/v1/journal/events/{id}`.
This works without the original chat receipt. Clearing the visitor cookie loses access to
that visitor's journal. A confirmed deletion is permanent.

Changing the workout note resets Activity to **Detect from note**. On save, the API
uses the note to update the title and muscle highlights together. For example,
`trained chest` highlights the chest, while `push-ups` highlights the chest and triceps.
A note with multiple recognized exercises shows **Mixed workout**. For an unfamiliar
exercise, choose an activity manually. The editor keeps detailed notes intact and
asks you to resolve a conflict if your new selection contradicts a recognized exercise.

The gateway also permits read-only `/api/v1/tools/availability`. All other API paths, including
uploads and account administration, are blocked. API identity and arithmetic remain server-owned.
The historical CPU profile fixes both model endpoints to `http://demo-ollama:11434` and mounts
reconciliation read-only. External endpoint overrides belong to `make web-demo-external`.
Cloud provisioning, RAG corpus ingestion and personal data ingestion are outside this target.

The profile uses localhost ports 3000 (web) and 8001 (API); its database has no host port.
It does not start the personal `api`/`db` stack. Use `make web-demo` for first startup: it
creates the manifest before the frontend mounts the file.

## Dates and replay

The default demo shows a stable 30-day synthetic history ending **today in
America/New_York**. `healthops.demo_data.observations` uses independent seeded noise and
missing days for Apple Health and Google Health around shared activity patterns. Their
curves cross instead of differing by a fixed offset. There are 259 observations across steps, resting heart rate, sleep duration, heart rate,
HRV SDNN, HRV RMSSD, active energy and exercise duration; zero steps and missing records
remain distinct. Heart rate, SDNN, energy and exercise use only Apple Health; RMSSD uses only
Google Health, matching the current ingestion paths. SDNN and RMSSD are separate definitions,
not interchangeable readings. The three original curves retain their values.
For Google Health RMSSD comparisons with no samples in either period, coverage counts
valid vendor daily summaries. Each recorded day has equal weight. If either period has raw
samples, both periods use sample means to keep the comparison consistent.
Sleep is a vendor daily total, not an invented overnight sample. Today's values are
illustrative synthetic daily values, not an assertion of a completed real day.

`make web-demo` initializes this window without recreating the account. On page entry,
`/demo-config` verifies the configured synthetic identity and calls the internal authenticated
`POST /v1/demo/refresh`. The API uses its own calendar date, validates the production observation
schema, and atomically replaces only that account's generator-owned `web-demo-v1-`,
`web-demo-v2-` or `web-demo-v3-` records. An advisory transaction lock serializes simultaneous refreshes.
Identical fingerprints make same-day refresh a no-op. Other records and accounts remain intact.
The API flag `HEALTHOPS_DEMO_ROLLING_DATES=true` is restricted to isolated synthetic demo/test
databases and is off by default. The browser proxy does not expose the internal refresh route.

The visible page checks every 60 seconds, on focus/navigation and before submitting a question.
After a date change it reloads plots and suggestions and clears the old conversation, including
pending clarification, so an old date scope is not replayed. Closed pages need no background
job: the next visit materializes the current window. No data is shifted merely by relabeling
charts. The manifest stores bootstrap metadata; in rolling mode the API response is authoritative,
including when the deployment mounts the manifest read-only. An explicit initializer
`--end-date YYYY-MM-DD` creates a fixed window for reproducible tests instead.

The initializer renews a revoked token or a token with less than one day remaining, retaining
the same account. The previous token is revoked; its replacement is published atomically with
mode 0600. A valid token is reused. Missing credentials for an existing database or a mismatched
identity fail closed: preserve local state and the volume together. These cases require operator
recovery, not silent account recreation. Legacy v1/v2 manifests are explicitly upgraded in place;
no database reset or volume deletion is needed. This generator does not alter DVC datasets,
evaluation fixtures or personal HealthKit history.

## UI states and contracts

`web/static/domain.js` mirrors the iOS daily-value precedence: sample mean before daily summary
for point metrics; daily total before summed intervals for cumulative metrics. The API decimal
text is retained for labels, with numeric conversion used for plotting. A missing record, an
unusable value, and a recorded zero have distinct representations.

`app.js` renders all five current card kinds: daily table, comparison, availability, reference,
and reconciliation. Comparison cards show each window, data coverage, values and a unit-bearing
difference; daily tables show per-row statistics when bases differ. Unsupported kinds get an explicit fallback. Text is rendered with
`textContent`; reference links allow only HTTP(S). The UI uses the API's checked `answer`, never
raw `model_text`. Verified, generated, fallback, incomplete, and unverified answers retain their
distinct labels. A checked source match is not described as a clinical safety review.

Pending clarification stores `conversation_id` and `conversation_version` together. Options
start unselected and submit server-authored `reply_text`. Changing source, starting over, or
disconnecting invalidates that continuation. Abort and generation counters prevent late answers
from updating a newer session; canceling browser waiting does not promise server cancellation.
HTTP 401 clears the account; 409 starts a fresh clarification; 429 honors `Retry-After` without
automatic resubmission. Network failures, timeouts, partial chart failures, empty ranges, and
HTTP 200 `status=model_error` are visible states.

Within-window change questions (for example, how resting heart rate changed from one date to
another) route to a single-window summary. They do not invent a previous comparison period.
Explicit comparisons against another period still require a grounded, earlier baseline.
Run `uv run python scripts/eval_window_routes.py` inside `src/api-service` for six opt-in
live-model routing checks; results stay in its ignored `.local/eval/` directory. These small
checks supplement deterministic protocol tests and do not establish general routing accuracy.

## Development and verification

The runtime needs no Node build step. Node is used for presentation-rule tests and ESLint only.

```bash
cd src/web-frontend
uv sync --locked --group browser
npm ci
uv run ruff check .
uv run ruff format --check .
npm run lint
npm test
uv run pytest -q tests/test_gateway.py --cov=web
uv run --group browser playwright install chromium
```

Browser tests start a real API, gateway, and Chromium against the isolated test database:

```bash
# From the repository root; sync api-service dependencies first inside that service.
docker compose -f docker-compose.yml -f compose.browser-test.yml --profile test up -d test-db
export HEALTHOPS_TEST_DATABASE_URL=postgresql+psycopg://healthops:test-only-password@127.0.0.1:55434/healthops_test
bash scripts/test_web_browser.sh
```

The script uses ports 8002 and 3001 and refuses an already running service on either port.
The browser logs a workout and a meal together, reloads, and edits and deletes individual
entries using the visible controls. It checks the saved list and body map across reloads.
It also edits the same workout repeatedly, checks the title and all highlighted regions
after each save, and covers custom notes, conflicting selections and mixed workouts.
Separate tests exercise batch Undo and compare two weeks of Google Health RMSSD, including
days without records. These journeys run in CI, independently of the live model gate in CD.
`tests/serve_web_fixture.py` in the API service supplies deterministic LLM turns; authentication,
upload, summary calculations, clarification handling, verification, PostgreSQL, and rendering
remain real. The fixture refuses any database name other than `healthops_test`. Separate browser
cases inject error responses and unsafe card content to exercise UI boundaries. These are
wiring and state tests, not live model-quality measurements. They cover Chromium and a mobile
viewport, not Safari, Firefox, assistive-technology certification, or production load.

GitHub Actions runs these checks in the `web-frontend` job and builds the web image in `build`.
It uploads coverage/JUnit reports without tokens or browser traces. The API job runs initializer
unit tests. See [repository testing notes](../../docs/testing.md) for observed results and limits.

The local UI is the current reviewable design. A Figma screen was attempted but could not be
saved after the connected Starter tool quota was exhausted; no Figma parity is claimed.

### Latency diagnostics

Expand **Request timing** on an answer or clarification to inspect client request/decoding,
answer DOM updates, shared API stages and available model-server load/prompt/generation times.
The gateway preserves API timing headers and adds its own identity/upstream/total durations.
See [request timing](../../docs/request-timing.md) for the interpretation and local observations.
The same backend instrumentation is available to iOS; updating this local demo does not update
a cloud-backed phone installation.


## Device reconciliation in the assistant

Ask "Which device is more accurate with my resting heart rate?", choose **Yesterday**, and
confirm. The router retains the metric and requests only the missing day. The shared API calls
`reconcile_devices` using stored synthetic readings and the CPU Transformer history window.
The evidence card includes q50, the nominal 90% interval, recorded values and deviations.
"Closer to the estimate" does not prove device accuracy; the synthetic-trained model's
qualifications remain visible. Only one supported metric and one day are accepted. No-data,
unsupported metrics, requests to invent records and medical judgements retain their guards.

The real local November 25 replay completed with a reconciliation card and a generated Step 32
answer. Scripted browser tests separately verify the collapsed controls and point highlighting;
these UI tests do not measure model quality.


## Synthetic Demo reference library

Chat and embedding services have separate settings. With the vLLM router and Step 32 Writer,
set `WEB_DEMO_EMBEDDING_BASE_URL` to an Ollama endpoint serving `nomic-embed-text` (768 dimensions).
The default is `http://host.docker.internal:11434`; it is not the vLLM chat port.
The currently tested Mac setup uses an existing native Ollama embedding model. This optional
RAG setup is separate from the CPU-only `make web-demo-cpu` model installer; a fresh installation
must also provide the embedding service/model before running this ingestion command.

From the repository root, with Docker running and that embedding model available:

```bash
make web-demo-rag
```

This downloads only the reviewed sources listed in `knowledge/sources.yaml`, verifies their
SHA-256 hashes, and ingests them plus the project-owned notes into **demo-db / healthops_web_demo**.
The ingestion command rejects non-synthetic mode or a different database target before connecting.
Downloaded third-party texts remain ignored under `src/api-service/.local/knowledge/`.
Reruns atomically replace each source's chunks. Do not use `make rag` for this isolated Demo:
that older target belongs to the separate development API/database.
When changing the embedding endpoint, recreate the Demo API with the same endpoint setting.

Try these questions in a new conversation:

- `What is the difference between SDNN and RMSSD?`
- `How much sleep do public guidelines recommend for adults?`
- `What does the card warning overlapping_intervals mean?`
- `Why are Apple Health and Google Health shown as separate lines?`

Successful retrieval produces **reference** evidence cards with source links and quotations.
The reference path intentionally uses server-verified quotations, not the narrative Writer.
General guidelines are supported; personal diagnosis, treatment and medication advice remain
refused. Chinese questions are routed as Chinese; retrieval uses English search terms for the
current English corpus. An untranslated query gets at most one argument-repair turn before
retrieval. Quotations remain in the source language. Missing embeddings produce a library-unavailable message, distinct from a successful
search with no matching passage. Source screening and quotation limits remain enforced.


### Focused reference answers

The existing `lookup_reference` tool resolves known warning identifiers directly from the
same Python definitions used by data tools. This path needs no embedding service or vector
index, but the ordinary assistant router and planner still run. Unknown warning identifiers
produce a controlled no-definition response rather than a textbook substitute.

Other questions retrieve only from a topic-specific source allowlist, applied in SQL before
nearest-neighbor selection. Product channel questions use project guidance; reconciliation
questions use the experimental model documentation. Vendor definitions and selected public
sleep/activity/heart references have separate scopes. Project guidance is split into short
sections. The tool screens full chunks, chooses short contiguous excerpts, and returns at most
two sources within a total 600-character excerpt budget and each source's existing quote cap.

The answer shows excerpts and evidence identifiers. **Sources** is collapsed by default and
contains titles, publisher, links, excerpts and qualifications. Reference text remains
extractive; it is not generated or paraphrased by Step 32 Writer. Personal medical requests
remain refused, including a reference question combined with a request for diagnosis.

Local observations and remaining limits: [focused reference verification](../../docs/evidence/rag-focused-local-20261129.md).


### Project source viewing and Writer details

Project references use **View project source** to show the current installation's indexed
project document, or the definitions used by its running API. This authenticated operation
accepts only known project paths and never fetches a supplied URL or arbitrary local file.
It does not require the new document to have been pushed to GitHub. Third-party references
retain their external source links. An unavailable project document produces an explicit error.
The displayed index is the current installation, not an immutable historical document archive.

Reference answers deliberately quote evidence directly. Their API `not_eligible` Writer state
now includes `reference_extracts`; the browser explains that Writer was not used because the
answer quotes source material. This does not imply a disconnected or failed Step 32 model.
Generated/fallback Writer states for numerical answers keep their existing labels.
For a verified fallback, **Answer details** explains known final Writer failures in plain
language. An earlier draft warning can be repaired and does not diagnose a final failure.
For a complete, standalone English device comparison with two readings and no additional
quality alerts, the browser shows a concise comparison with the accuracy and model limitations.
**Answer details** retains the full checked summary. **Evidence and sources** retains the
readings, prediction interval and warnings. The API answer and evaluation records stay unchanged.

User message bubbles fit their content, remain right-aligned, and wrap at the previous desktop
maximum width (92% of the turn); mobile bubbles can use the available width.
