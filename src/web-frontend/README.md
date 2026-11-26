# HealthOps browser demo

A local browser client for a synthetic account: daily activity and sleep charts, questions,
explicit clarification, and expandable evidence cards. The iOS client remains responsible for
HealthKit uploads. This service serves static HTML/CSS/JavaScript through FastAPI and forwards
an allowlist of authenticated API operations; it owns no health database or model.

## Start and explore

Prerequisites: Docker with Compose, `make`, and an existing Ollama endpoint with `qwen3:8b`
for routing/tools plus the verified `healthops-writer-focused16-step32:q4_K_M` artifact for
the selected answer Writer. The default endpoint is the host at port 11434. If Ollama is installed
but stopped, run `ollama serve` in another terminal. An unavailable model produces a visible
model error; charts do not require a model. No model weights are downloaded by this command.
The Step 32 model must actually be imported; assigning its name to base weights is not valid.
The previously verified serving manifest SHA-256 is
`bc05fa43cc211a45dc0e6385f920abde7a2410c0865e35f3dcf8b0725d7d9251`, and its GGUF weights SHA-256 is
`c756f03137ac9cf77e16f9f2da9fe822385c2bebc579f8aa974b20cd597f5b11` (Q4_K_M).
An unavailable Writer falls back to the verified data summary and is labeled as unavailable;
it never silently uses the base model as Step 32. To intentionally run without a Writer, use
`WEB_DEMO_NARRATIVE_ENABLED=false make web-demo`. `WEB_DEMO_WRITER_MODEL_NAME` selects another
already-installed Writer explicitly. **Answer details** distinguishes routing/tool model,
answer Writer (or configured Writer on fallback), and Writer status.

From the repository root:

```bash
make web-demo
# Later, stop this demo while preserving its account and dates:
make web-demo-stop
```

1. Open <http://127.0.0.1:3000>.
2. Open `src/api-service/.local/web-demo/credentials.json` locally and paste its `token` into
   **Account**. Do not share or commit that file. The initializer sets its permissions to 0600.
3. **Overview** shows steps, resting heart rate, and sleep duration for 7 or 30 days. Each
   provider stays separate; gaps are not zeroes. Expand **View daily values** for the table.
4. **Ask your assistant** offers questions with explicit dates taken from the demo manifest.
   Choose a source, send a question, and expand **Evidence and sources**. Ambiguous requests
   may ask for explicit clarification. **New question** clears the pending continuation while
   retaining completed answers in the tab; **Disconnect** clears the account and history.

The token lives only in JavaScript memory, not cookies, URLs, or browser storage. Reloading
requires reconnecting. The frontend container mounts only public `demo.json` date metadata,
not the credentials directory. The gateway checks `/v1/me` before every operation and rejects
backends whose `data_mode` is not `synthetic`.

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
ingestion, and reconciliation checkpoint installation are not part of this demo target.

The profile uses localhost ports 3000 (web) and 8001 (API); its database has no host port.
It does not start the personal `api`/`db` stack. Use `make web-demo` for first startup: it
creates the manifest before the frontend mounts the file.

## Dates and replay

`healthops.web_demo.ensure_manifest` freezes a 42-day interval ending yesterday in
`America/New_York` on the first run. Later runs reuse that interval and account even when the
calendar changes. The browser defaults to the saved end date; it does not send a fake `today`
to the assistant. Prefer the explicit-date suggestions when returning to an older demo.

`observations` generates 231 synthetic records across two providers and three metrics,
including missing days and a zero-step day. Local-midnight daily records preserve DST offsets.
The bootstrap uses stable source IDs, the normal batch upload endpoint, and the required
`X-HealthOps-Data-Kind: synthetic` marker. Replays are duplicates, not new history. A PostgreSQL
advisory lock serializes initializers across the account-creation commit.

The 30-day demo token can expire. The initializer deliberately refuses to recreate an account
when credentials disappear while its database still contains users. Preserve both local state
and the volume together; use the existing API operator CLI for token rotation. Changing only
`demo.json` is not a supported way to move existing observations to new dates. For a genuinely
new demo, intentionally reset only this profile's database and local state after preserving
anything needed; never run a blanket `docker compose down -v` against other application data.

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
