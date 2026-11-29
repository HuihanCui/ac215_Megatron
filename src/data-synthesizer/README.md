# Data Synthesizer

Generates the hybrid synthetic cohort. The LLM never writes measurements: real datasets give
the distributions, a statistical generator writes the numbers, the LLM adds life-event context
and Synthea adds clinical background.

| | |
|---|---|
| Input | `data/processed/canonical/<INPUT_DATA_VERSION>/`, the Synthea tables of the raw version it came from, `configs/*.yaml` |
| Output | `data/synthetic/<OUTPUT_DATA_VERSION>/` (see below) and the manifest |
| Environment | `INPUT_DATA_VERSION` (`canonical-*`), `OUTPUT_DATA_VERSION` (`synthetic-*`), `CONTEXT_LLM_BASE_URL` (required; default `http://host.docker.internal:11434`), `CONTEXT_LLM_API_KEY` (bearer token of a protected endpoint), `CONTEXT_LLM_CONCURRENCY` (optional, overrides `llm.concurrency`), `DATA_ROOT`, `CONFIG_DIR`, `GIT_COMMIT` |

## Steps

| Step | Module | Config | What happens |
|---|---|---|---|
| Calibrate | `calibrate.py` | `fitbit.yaml`, `apple_watch.yaml` (`calibration`) | From NetHealth: steps, sleep, bedtime, daily mean HR, exercise frequency (between-user spread, within-user day-to-day SD, lag-1 autocorrelation, day-of-week pattern) and missingness (single missing days, multi-day gaps, missing nights). From BIDSleep: resting HR proxy (10th percentile of overnight HR), HR noise, HR coverage gaps, sleep per night. Saved as `calibration.json`. |
| A. Baselines | `baseline.py`, `clinical.py` | `baseline.yaml` | Each user gets stable personal baselines drawn from the calibrated population distributions, shifted by their Synthea profile (age, obesity, hypertension, diabetes, beta blockers). HRV uses a prior. |
| B. Trajectory | `trajectory.py` | `trajectory.yaml` | Day by day: baseline + AR(1) deviation + sleep debt + training load + context effects. Consecutive short nights raise resting HR and lower HRV gradually. |
| C. Context | `context.py` | `context_generation.yaml` | An LLM writes one personal event schedule per user (every cohort), from a thread pool of `llm.concurrency` workers. Events are structured (`stress`, `workout`, `travel`, `illness`, `subjective_fatigue`) and validated against a schema; the `seed_library` entries are only few-shot names in the prompt. A user whose answers are still invalid after `llm.max_attempts` (5) is excluded from the cohort, listed with the reason in `excluded_users.json` and counted in the manifest (`users_excluded`); when more than `per_user.max_excluded_fraction` of the users are lost the run stops with exit code 2 and no manifest. Before any call the endpoint is probed (`/api/tags` or `/v1/models`); if it is unreachable and nothing is cached, or `CONTEXT_LLM_BASE_URL` is `off`, the run stops with exit code 2. |
| D. Synthea | `clinical.py` | `baseline.yaml` | Active conditions and medications at the reference date become flags and prompt context. |
| E. Devices | `observe.py` | `apple_watch.yaml`, `fitbit.yaml` | The same latent day is observed separately: Apple Watch as HealthKit samples (HR every 10/15 min, daily RHR, nightly SDNN) and interval totals (hourly steps, exercise, asleep segments); Fitbit as daily totals and summaries (steps, mean HR, RHR, RMSSD, active minutes) and one sleep log per night. Since synthetic-v0.2 each model reports `latent + device bias + noise`. |
| Device bias | `device_bias.py` | `apple_watch.yaml`, `fitbit.yaml` (`bias`) | Systematic device error from literature priors: a device constant, a per-user offset drawn once from its own random stream, and a context term (illness or travel nights, hard workouts, low-activity days) for sleep, steps and resting HR. Every applied value is saved; without a `bias` block the output equals synthetic-v0.1 ([docs/device-bias.md](../../docs/device-bias.md)). |
| Missingness | `missingness.py` | `missingness.yaml` | Per provider: not worn, multi-day gaps, sync failure, battery depletion, nights not worn, metric dropout, HR sample dropout. Fitbit rates are calibrated on NetHealth; Apple Watch rates are priors except HR sample dropout. |

`calibrated` in a config means the value is estimated from canonical real data; numbers are
priors chosen by hand and must be reviewed before they are reported as findings.

## Outputs

| File | Contents |
|---|---|
| `observations_healthkit.parquet`, `observations_google_health.parquet` | Canonical rows (same schema as real data, `provenance_dataset = synthetic`) |
| `users.parquet` | Cohort (`apple_watch_only`, `fitbit_only`, `paired`), Synthea profile, baselines, context source (`llm_per_user`); excluded users are absent, their `user_id`s and random streams are not reused |
| `latent_daily.parquet` | True daily state and context per user (ground truth for evaluation) |
| `context_events.parquet` | Every event with its source (`llm_per_user`) |
| `missingness_events.parquet` | Every missing-data decision (ground truth for "not enough data" answers) |
| `device_bias_daily.parquet` | The device bias applied to every user, day, provider and metric (`bias_constant`, `bias_user`, `bias_context`, `bias_total`); ground truth for reconciliation models |
| `calibration.json`, `llm_cache.jsonl`, `excluded_users.json` | Fitted statistics, raw LLM answers (one line per request, including failed attempts; the file stays open for the run and is synced every 500 answers), excluded users with the last error |

Reproducibility: one seed (`baseline.yaml`), a separate random stream per user (indexed by the
user's position in the full table, so excluding a user shifts nobody else), and cached LLM
answers: every request, including failed attempts, is appended to the version's
`llm_cache.jsonl` under a hash of (model, system prompt, user prompt, schema), and a rerun of
the same version replays it without calling the model. `llm.reuse_cache_from` replays an
earlier version's cache the same way (`null` for `synthetic-v0.3`, whose prompts and users
differ from `v0.1`/`v0.2`). When the model is offline but a cache exists the client runs in
replay-only mode: a prompt that is not cached fails that user's attempt instead of waiting.
The LLM client mirrors the API assistant's backends (Ollama native `/api/chat` with
`think: false`, or an OpenAI-compatible endpoint such as vLLM with `chat_template_kwargs:
{enable_thinking: false}` and `response_format: json_schema`); a bearer token from
`CONTEXT_LLM_API_KEY` is sent when set. The configured endpoint for `synthetic-v0.3` is vLLM
serving `Qwen/Qwen3-4B-Instruct-2507` on a Cloud Run L4 GPU
([src/deployment/context-llm](../deployment/context-llm/README.md)); `uv run context-llm-check
--sample 96` sends real prompts through the real client and measures the throughput before a
build. A host Ollama (`backend: ollama`, `qwen3:4b`) is reachable from the container at
`http://host.docker.internal:11434`. With one L4 GPU the context step and model training cannot
share the card: generate the version first, then train.

History: `synthetic-v0.1` and `v0.2` (5000 users) used an earlier design with an LLM-written
event library sampled for most users and 500 personal schedules for paired users (observed
2026-10-19, `qwen3:4b` through Ollama: all 500 schedules valid, 38 library templates, about
2.5 minutes for the 5000 users after the LLM step; counts in `data/manifests/synthetic-v0.1.yaml`).
The library path was removed for the next version: `configs/baseline.yaml` now sets 50,000
users and every user gets a personal schedule: `synthetic-v0.3` (2026-11-29, vLLM on an L4, 0 users
excluded, about 17 hours for the 50,000 schedules; [checks](../../docs/evidence/synthetic-v0.3-checks.md)).

Checks of a finished version (`report.py`): `uv run synthetic-report --version synthetic-v0.3
--data-root ../../data --baseline ../../data/manifests/synthetic-v0.2.yaml --out checks.md`
writes a Markdown report with the schedule diversity (events per user, distinct event names,
share of events reusing a few-shot template name), the context distribution over user-days,
the share of days without a value per provider and metric, the planned missingness events per
user next to the baseline manifest, the mean applied device bias next to the baseline, and the
residual check of the bias layer (Fitbit resting heart rate: observation minus latent minus
recorded bias). Observations are streamed by row group, so the 50,000-user version fits in a
laptop's memory. The same schedule statistics are written into the manifest (`stats.schedules`)
when a version is built. The cloud run of the whole chain is described in
[src/deployment/data-pipeline](../deployment/data-pipeline/README.md).

```bash
docker compose --profile data run --rm data-synthesizer      # from the repository root
uv run pytest -q                                              # in this folder (offline smoke test)
```
