# HealthOps browser demo

A local browser client for a synthetic account: daily activity and sleep charts, questions,
explicit clarification, and expandable evidence cards. The iOS client remains responsible for
HealthKit uploads. This service serves static HTML/CSS/JavaScript through FastAPI and forwards
an allowlist of authenticated API operations; it owns no health database or model.

## Start and explore

The standard MS4 entry runs Ollama **inside Docker on the local CPU**. It does not
require a host Ollama installation, Python environment, model files, cloud VM or token.
Prerequisites are Git, `make`, Docker with Compose v2, internet for the initial downloads,
at least 14 GB available to Docker (16 GB recommended), and about 25 GB free disk space.
On Windows, run the command in WSL2 with Docker integration. Docker Desktop on macOS/Windows
uses a local Linux VM backed by the same computer's CPU and RAM; no cloud is involved.
The startup command checks Docker memory before building. CPU inference can take minutes.

**Distribution status:** the automatic downloader and pinned release manifest are implemented.
Publication to the existing repository Release is awaiting team approval and clarification
of the course pre-submission sharing policy. The repository is still private. Until those release assets are published and anonymously verified, a fresh clone
cannot complete this entry. Do not present the distribution requirement as already satisfied.

`compose.web-demo-cpu.yml` adds a one-shot `demo-artifacts` job and a private `demo-ollama`
service. The job downloads the base Qwen3 blobs from the public Ollama registry and the
Step 32 Writer / accepted reconciliation artifacts from the pinned release URLs in
`healthops/demo-artifacts.json`. Each segment and complete file is checked with SHA-256;
Ollama manifests are installed last. Downloads retry up to three times. Successful complete
files are reused after verification on the next run; an interrupted file restarts its download.
The two model stores are Docker named volumes, not files to copy manually into the repository.
No model weights, tokens, account records or training data are included in Git or images.

The routing model remains `qwen3:8b`; the Writer remains
`healthops-writer-focused16-step32:q4_K_M`, with manifest SHA-256
`bc05fa43cc211a45dc0e6385f920abde7a2410c0865e35f3dcf8b0725d7d9251`.
Reconciliation remains the accepted checkpoint
`aa0ade6eaac5c5c8f03a235268442afa66f38e90a630782517727e6c655c5fef`.
A missing or corrupt artifact fails startup; it never substitutes a base Writer or disables
reconciliation. The checkpoint's accepted evaluation and serving metadata are also pinned.

For an existing developer setup with host-native Ollama or another prepared model endpoint,
use `make web-demo-external`. That explicit alternative retains the old artifact/host setup
requirements (`scripts/prepare_web_models.py` and `scripts/prepare_demo_reconciliation.py`).
On Apple Silicon, native Ollama can use Metal and may be much faster than the portable CPU
entry. `make web-demo-vllm` continues to use the external-server path; this change does not
provision cloud VMs or Kubernetes. The vLLM target now selects both the router and
Step 32 LoRA Writer on the same prepared vLLM server; it does not need an Ollama Writer.
See the [shared Web/iOS vLLM configuration](../deployment/vllm/README.md).

From the repository root:

```bash
make web-demo
# Later, stop this demo while preserving its account and dates:
make web-demo-stop
```

1. Open <http://127.0.0.1:3000>.
2. The synthetic demo connects automatically and opens **Overview**. There is no Account
   screen or token form. Open `/#ask` to go directly to **Ask your assistant**. If the demo
   is unavailable, use **Retry demo**; no question is automatically replayed.
3. **Overview** shows all eight supported metrics for 7 or 30 days. Each
   provider stays separate; gaps are not zeroes. Apple Health uses solid blue and Google Health
   dashed orange. Hover, focus or tap a point to see its date/value and emphasize the
   whole source series; the other source fades. Expand **View daily values** for the table.
4. **Ask your assistant** offers questions with explicit dates taken from the demo manifest.
   Choose a source, send a question, and expand **Evidence and sources**. Ambiguous requests
   may ask for explicit clarification. After confirmation the choices collapse into **Submitted
   scope**; cancelling or changing source also closes obsolete controls. **New question** clears the pending continuation while
   retaining completed answers in the tab; **Clear chat** removes this tab's conversation and
   cancels waiting without disconnecting the demo or deleting any stored records.

In local mode the token lives only in JavaScript memory, not cookies, URLs, or browser storage.
Public HTTPS sessions use a 256-bit visitor cookie (host-only, Secure, HttpOnly,
SameSite=Strict, renewed for 30 days at connection). The API credential stays at the
gateway. Sample device observations use the seeded account. Journal entries, dates,
Assistant continuations and rate limits use the visitor's database identity. Reloads
and tabs in the same browser profile share that identity. A fresh profile or clearing
the cookie starts an empty journal. Cookie expiration does not delete database rows.
Deploy the visitor-aware API and journal migration before the frontend. The gateway
checks API support before forwarding public journal or Assistant requests.
The opt-in local gateway mounts demo state read-only, outside the static directory.
`POST /demo-session` checks a loopback Host, exact same Origin and a custom header, then validates
the credential against the synthetic API and matching account before returning it to tab memory.
It is disabled by default outside this localhost-only Compose profile. This convenience endpoint
is not production login and must not be exposed through a public tunnel. `/demo-config` contains
only dates/version/timezone and the availability flag, never credentials. The gateway checks `/v1/me` before every operation and rejects
backends whose `data_mode` is not `synthetic`.


`make web-demo` finishes by asking a real, explicit-date resting-heart-rate question through
`/api/v1/assistant/ask` on the gateway. It requires an answered/complete response, evidence cards,
`qwen3:8b` routing and a generated Step 32 narrative. A failed smoke makes the command fail while
leaving the services running for diagnosis. Its credential-free summary is saved to
`.local/web-demo/smoke.json`. The CPU request has a 20-minute assistant deadline and a 21-minute gateway timeout.
The browser reads a gateway-derived deadline from `/demo-config` and waits five seconds
longer (1265 seconds for CPU). These larger limits apply only to the CPU demo; the normal
API and gateway defaults are unchanged.
For presentation-only work, explicitly opt out with `WEB_DEMO_SMOKE=false make web-demo`.
Skipping the smoke is not a real-model acceptance run. `make web-demo-stop` stops the
private demo Ollama container while retaining downloaded models and synthetic history.

## Service boundaries

| Component | Ownership |
|---|---|
| Browser + `web/main.py` | Rendering and transient UI state; fixed same-origin gateway |
| `demo-api` | Existing API image: authentication, tools, assistant, verification, cards |
| `demo-db` | Dedicated `healthops_web_demo` PostgreSQL database and volume |
| `demo-migrate` | Existing Alembic revisions against this dedicated database |
| `demo-init` | Operator-only account creation and synthetic upload through the existing API |
| `demo-artifacts` | Existing API image runs pinned downloads into dedicated model volumes |
| `demo-ollama` | CPU-only base and Step 32 serving, no published host port |

The browser calls `/api/v1/me`, `/api/v1/tools/daily-summary`, and `/api/v1/assistant/ask`.
Journal uses owner-scoped GETs to /api/v1/journal/events and /api/v1/journal/days. Public writes go through Assistant.
The gateway also permits read-only `/api/v1/tools/availability`. All other API paths, including
uploads and account administration, are blocked. API identity and arithmetic remain server-owned.
The standard CPU entry fixes both model endpoints to `http://demo-ollama:11434` and mounts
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
RAG setup is separate from the CPU-only `make web-demo` model installer; a fresh installation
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

User message bubbles fit their content, remain right-aligned, and wrap at the previous desktop
maximum width (92% of the turn); mobile bubbles can use the available width.
