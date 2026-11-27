# HealthOps browser demo

A local browser client for a synthetic account: daily activity and sleep charts, questions,
explicit clarification, and expandable evidence cards. The iOS client remains responsible for
HealthKit uploads. This service serves static HTML/CSS/JavaScript through FastAPI and forwards
an allowlist of authenticated API operations; it owns no health database or model.

## Start and explore

Prerequisites: Docker with Compose running, Python 3, `make`, and the Ollama CLI installed
on the local machine. The startup target checks Ollama, starts the local daemon if needed,
and pulls the public `qwen3:8b` routing/tool model if absent. Existing models are reused.
The default container endpoint is `http://host.docker.internal:11434`; on macOS this uses
host-native Ollama GPU acceleration rather than CPU-only inference in Docker Desktop.

The custom Step 32 Writer is a separately distributed artifact. On this reviewed machine it
is already installed. On another machine, obtain the verified Ollama export from the team and
place it under `.local/models/writer-step32/` (or set `WEB_DEMO_WRITER_BUNDLE`). The bundle layout is:

```text
manifests/registry.ollama.ai/library/healthops-writer-focused16-step32/q4_K_M
blobs/sha256-<digest>  (every config/layer referenced by the manifest)
```

The startup validates the manifest SHA-256
`bc05fa43cc211a45dc0e6385f920abde7a2410c0865e35f3dcf8b0725d7d9251` and every blob before importing
an absent Writer. The Q4_K_M weights digest is
`c756f03137ac9cf77e16f9f2da9fe822385c2bebc579f8aa974b20cd597f5b11`.
A missing bundle or mismatched installed Writer fails startup explicitly; base weights are never
relabeled as Step 32. Model artifacts stay outside Git. Automated distribution of this private
artifact to a fresh reviewer machine is still a handoff prerequisite, not a completed feature.
The target never starts a cloud VM. A custom `WEB_DEMO_MODEL_BASE_URL` must already serve both
models; automated daemon startup/import applies only to the local default endpoint.

The demo also requires the accepted CPU reconciliation bundle at
`.local/models/reconciliation/` (or `WEB_DEMO_RECONCILE_DIR`), containing `transformer.pt`,
`meta.json`, `serving.json` and `evaluation.json`. `scripts/prepare_demo_reconciliation.py`
checks the existing promotion report, policy, training revision and pinned weights SHA
`aa0ade6eaac5c5c8f03a235268442afa66f38e90a630782517727e6c655c5fef` before startup.
Obtain the verified bundle from the team's artifact channel; this command does not retrain
or download it. Compose installs the CPU inference extra and mounts the bundle read-only.
It is separate from Qwen3 / the Step 32 Writer and needs no GPU or new VM.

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
In public mode the browser receives only a non-secret marker; the gateway keeps the actual
API credential server-side. Reloading
automatically establishes a new in-memory session. Credentials are still initialized in a
0600 operator-only file; removing the login UI does not remove backend identity checks.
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
`.local/web-demo/smoke.json`. The initial request can take up to 150 seconds.
For presentation-only work, explicitly opt out with `WEB_DEMO_SMOKE=false make web-demo`.
A Writer-free diagnostic run also needs `WEB_DEMO_NARRATIVE_ENABLED=false`; neither opt-out
counts as a real Step 32 acceptance run. `make web-demo-stop` leaves shared Ollama running.

## Service boundaries

| Component | Ownership |
|---|---|
| Browser + `web/main.py` | Rendering and transient UI state; fixed same-origin gateway |
| `demo-api` | Existing API image: authentication, tools, assistant, verification, cards |
| `demo-db` | Dedicated `healthops_web_demo` PostgreSQL database and volume |
| `demo-migrate` | Existing Alembic revisions against this dedicated database |
| `demo-init` | Operator-only account creation and synthetic upload through the existing API |
| Existing Ollama endpoint | Shared model serving; it is not copied into the frontend image |

The browser calls `/api/v1/me`, `/api/v1/tools/daily-summary`, and `/api/v1/assistant/ask`.
The gateway also permits read-only `/api/v1/tools/availability`. All other API paths, including
uploads and account administration, are blocked. API identity and arithmetic remain server-owned.
The model endpoint is configurable with `WEB_DEMO_MODEL_BASE_URL`; it must be reachable from
`demo-api` and expose the existing Ollama contract. A shared model container on the same Docker
network can be addressed by its service name. Cloud provisioning, a new model container, RAG
and RAG ingestion are not part of this demo target. The accepted reconciliation checkpoint
is a verified local prerequisite mounted into the demo API.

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
