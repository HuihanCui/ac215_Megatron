# HealthOps

Explore your records and find sourced guidance on everyday health habits. HealthOps uses project documentation for connector questions, Wikipedia for public concepts, and CDC passages for general sleep and activity habits.

A two-metric association with a fixed window uses deterministic same-source pairing. For a conditional request such as “Did my resting heart rate drop this week compared with last week? If so, was it related to my heart rate?”, Deep Agents checks the comparison before deciding whether to request paired observations. The server restricts the follow-up to qualifying sources and renders the checked findings.

Harvard APCOMP215 Course Project

HealthOps answers questions about a person's own wearable data (Apple Watch through HealthKit,
Fitbit through Google Health). An iOS app uploads observations to a FastAPI + PostgreSQL
service. The synthetic browser assistant uses Vertex Gemini for journal intake and routing,
Deep Agents for supported conditional analyses, and deterministic tools for recorded values.
Visitors can log workouts and meals in the assistant and inspect their daily body map.
A data pipeline maps real Apple Watch and Fitbit
datasets to one canonical schema and generates a versioned synthetic cohort calibrated on them.
Docker Compose provides the local baseline; all committed examples are synthetic or public.

The optional [cross-device reconciliation tool](docs/reconciliation.md) connects the trained
14-day Transformer to the assistant. It produces qualified daily estimates and intervals on CPU.
The assistant selects the tool, and server-side checks enforce missing-data and short-history warnings.

## Milestone 5: verified delivery progress

The final acceptance plan is [PLAN.md](PLAN.md), with execution notes in
[PROGRESS.md](PROGRESS.md). The [evidence index](docs/evidence/README.md) distinguishes
local tests, actual model runs, cloud observations and work still awaiting verification.
The [MS5 architecture](docs/ms5-architecture.md) traces request, isolation and release boundaries.

- **Browser demo:** After configuring Google Application Default Credentials with Vertex access,
  run `HEALTHOPS_VERTEX_PROJECT=your-project make web-demo` and open http://localhost:3000.
  The API listens on http://localhost:8001. Each request uses the configured Google project.
  This synthetic profile supports journal and wearable queries. Cross-device reconciliation
  requires its trained bundle, and vector retrieval requires its separate embedding service
  and indexed corpus. Historical CPU deployment evidence uses `make web-demo-cpu`.
- **Kubernetes:** [deployment instructions](src/deployment/kubernetes/README.md) cover local
  initialization, shared PostgreSQL rate limiting, persistent storage, replica scaling and
  release rollback. The approved temporary cloud session verified HTTPS, network isolation
  and scaling, then cleaned up. The December [Vertex GKE deployment](src/deployment/kubernetes/VERTEX.md)
  returned an evidence-backed Gemini answer and scaled the API from two to four replicas.
- **CI/CD:** all eight application service images are in the CI build matrix, with a 70%
  Python coverage gate. [CD](.github/workflows/cd.yml) uses the successful main CI commit,
  immutable images, scoped keyless identities and a real-model release check. It remains
  disabled until its cloud acceptance checks and repository configuration are complete.
- **ML workflow:** the [validation gate](src/model-training/training/PROMOTION.md) rejects
  unsuitable candidates. [Retraining](.github/workflows/retrain.yml) is prepared for synthetic
  data or training-code changes, including guarded serving promotion, but remains disabled.
  A clean full-data CPU run passed the unchanged gate and was released into local kind.
  Code-only model retention and failed-image rollback passed with real Writer questions;
  automatic cloud retraining/deployment still requires runtime evidence.
- **Serving decision:** the [same-L4 comparison](docs/evidence/serving-l4-comparison-20261126.md)
  documents the earlier self-hosted Ollama Q4 deployment. vLLM is an optional shared backend
  for both Web and iOS; the experiment did not establish a framework-only speed ranking.
- **Final acceptance:** [official-requirement crosswalk](docs/delivery/ms5-crosswalk.md) and
  [local material checks](docs/delivery/README.md) (`make delivery-check`).
- **Final artifacts:** [submission checklist](docs/delivery/submission-checklist.md),
  [blog draft](docs/delivery/blog-draft.md) and [demo storyboard](docs/delivery/demo-script.md).
  A six-minute 720p local MP4 draft is available separately. Publication, final cloud footage,
  event URL/QR and personal assessments remain pending.

## Milestone 4: design, CI and automated testing

Milestone 3 ended with the model trained, served and deployed. Milestone 4 makes the
application deployment-ready and verifiable: a design document drawn from the code, a CI
pipeline on every push, and an automated test suite at three levels with coverage reports.

- **Application design document**: [docs/application-design.md](docs/application-design.md):
  the user interface and its primary flow, solution and technical architecture, the data-flow
  diagram, two sequence diagrams (a reconciliation question in the Ask tab; the HealthKit sync),
  the API contract summary and the code organisation. Every step names the file and function it
  comes from.
- **Continuous integration**: [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every
  push and pull request: ruff lint and format checks, locked `uv` installs, the API test suite
  against a PostgreSQL service container with the pgvector image the application uses, the test
  suites of the six other Python services, a coverage table per service in the run summary with
  HTML and JUnit reports as artifacts, the Compose definition validated from both entry points,
  and the API image built. No job touches Google Cloud.
- **Automated tests**: unit, integration and system tests, described with run instructions in
  [docs/testing.md](docs/testing.md). In the pre-browser CI baseline, the API service ran 803 tests at 95 %
  coverage (the historical threshold was 50%; the MS5 threshold is now 70%); the other Python services report 93 to 99 %, and
  model-training reports its served path (`training/`, 96 %) separately from the experimental
  writer fine-tuning toolchain (`writer_dpo/`, 57 %).
- **Integration tests added**: the app loading the checksum-pinned Transformer through its
  configuration and serving it over HTTP; a configured but unreachable model server (what the
  client sees while the model VM is stopped: `200` with `status: model_error`); one chained flow
  upload → tools → reconcile → ask. **System test**: one user's journey from operator onboarding
  through upload, Overview, two verified answers and token revocation
  (`src/api-service/tests/test_system_user_journey.py`).
- **Unit tests added** for the data-processor (BIDSleep mapping, versioning, the CLI, every
  validation rule), the data-collector and the synthea-generator (both previously untested),
  the data-synthesizer's LLM context module, and the pipeline submit path, all without network,
  Java or cloud access.
- **Browser frontend**: [src/web-frontend](src/web-frontend/README.md) adds an independent
  FastAPI static UI and same-origin gateway. Run `make web-demo`, then open
  <http://127.0.0.1:3000> for synthetic history, questions, clarification, and evidence cards.
  The demo opens automatically without an Account page or token form. Startup checks/imports the verified
  local models and finishes with a real Step 32 question. See the service README for the
  first-machine model artifact prerequisite and [MS4 closeout](docs/ms4-closeout.md) for acceptance evidence.
  The profile uses a dedicated synthetic API/database and reuses the existing model endpoint.
  The 30-day synthetic window rolls to today on access; same-day replay is idempotent. GitHub Actions
  adds gateway coverage, JavaScript tests, Chromium journeys, and a frontend image build.
- **iOS frontend**: [docs/app-mockup](docs/app-mockup/README.md) and
  [src/frontend-app](src/frontend-app/README.md). Its 71 Swift tests run on a Mac (`swift test`);
  CI validates the committed Swift payload against the Python schema.
- **Documentation fix**: a stopped model VM makes `/v1/assistant/ask` answer `200` with
  `status: model_error`, not 503; the Cloud Run and monitoring READMEs, both alert policies and
  the API contract now say so (verified by `tests/test_integration_flow.py`).

## Milestone 4 deliverables, where to find each one

| Objective / deliverable (course page) | Where it is in this repository |
|---|---|
| 1. Application design document | [docs/application-design.md](docs/application-design.md): UI wireframe and primary flow (section 1), solution architecture (2), technical architecture (3), data-flow diagram (4), sequence diagrams (5), API contract summary (6), code organisation (7), deployment readiness (8). Source records: [docs/architecture.md](docs/architecture.md), [docs/api-contract.md](docs/api-contract.md), [docs/app-mockup/](docs/app-mockup/README.md) |
| 2. APIs and frontend implementation | API: [src/api-service/](src/api-service/README.md) (endpoints and example calls); frontends: the browser demo [src/web-frontend/](src/web-frontend/README.md) (`make web-demo`, port 3000) and the iOS app [src/frontend-app/](src/frontend-app/README.md) with Simulator screenshots in [docs/app-mockup/](docs/app-mockup/README.md); local URLs and the one-command start: "Quick start" below and [application-design.md § 8](docs/application-design.md#8-deployment-readiness-what-milestone-4-asks-for) |
| 2. Containerisation | [docker-compose.yml](docker-compose.yml): api, db, migrate, test, rag-ingest, the four data containers, model-training; the `web-demo` profile adds the browser gateway and isolated synthetic API/database/initializer; `src/docker-compose.yml` is the template entry point. The iOS app is an Xcode build, not a container |
| 3. Continuous integration | [`.github/workflows/ci.yml`](.github/workflows/ci.yml); results under GitHub → Actions → "CI"; job list in [docs/testing.md](docs/testing.md#what-ci-does) |
| 4. Automated testing: unit, integration, system | [docs/testing.md](docs/testing.md): levels, locations, counts; integration tests `src/api-service/tests/test_integration_flow.py` and the database-backed files marked `integration`; system test `src/api-service/tests/test_system_user_journey.py` |
| 4. Coverage reports, ≥ 50 % on API and backend | The historical MS4 minimum was 50%; `fail_under = 70` is now enforced in `src/api-service/pyproject.toml`; tables in every CI run summary, HTML and XML in the `<service>-coverage` artifacts; observed values in [docs/testing.md](docs/testing.md#results-on-milestone4-ci) |
| 5. Test documentation | [docs/testing.md](docs/testing.md): tools, levels, how to run each suite locally, where to read results, limits (iOS tests on macOS only, scripted LLM, model-training read per package) |

## Milestone 3: what changed since Milestone 2

Milestone 2 ended with everything running locally in Docker Compose. Since then the system has
moved to the cloud, piece by piece, and gained a trained model. In short:

- **The data lives in a bucket.** The team's Cloud Storage bucket is the DVC remote, so `make dvc-pull`
  works for anyone on the project, and `synthetic-v0.2` adds a literature-based device-bias layer so
  there is something to reconcile ([data/README.md](data/README.md)).
- **Three reconciliation models are trained and compared** (LightGBM, Transformer, Diffusion), with
  every run tracked in Weights & Biases ([src/model-training](src/model-training/README.md)).
- **Training is serverless on Vertex AI**, as single custom jobs and as a pipeline, on CPU or on an
  NVIDIA L4 GPU.
- **An ML workflow on Vertex AI Pipelines** prepares the data, trains the Transformer once per
  context window on the GPU and compares the windows ([src/ml-workflow](src/ml-workflow/README.md)).
- **The API runs on Cloud Run** with a private Cloud SQL database and a model VM for the assistant
  ([src/deployment/cloud-run](src/deployment/cloud-run/README.md)).
- **The trained model is served by the API.** The 14-day Transformer is the assistant's new
  `reconcile_devices` tool (`GET /v1/tools/reconcile?metric=&date=`): an estimate of the true
  value with a 90 % interval, each device's deviation, and four data-sufficiency red flags
  (`history_short`, `sparse_window`, `single_device`, `wide_interval`) that force the sentence
  "Data may not be sufficient; the result may not be reliable." Design in
  [docs/reconciliation.md](docs/reconciliation.md); 42-scenario evaluation and the Cloud Run
  rollout in [docs/evidence/reconciliation-cloud-2026-11-08.md](docs/evidence/reconciliation-cloud-2026-11-08.md).
- **The assistant has a complete question-to-answer pipeline**: routing and clarification,
  scoped tools and evidence cards, Python evidence preparation, an optional writer/editor,
  deterministic output formatting, and input/final guardrails
  ([assistant pipeline](#assistant-pipeline-from-question-to-answer)).
- **Monitoring**: Cloud Logging for every job, pipeline step and API request, a Cloud Monitoring
  dashboard and a 5xx alert for the API, W&B for training.

The sections below walk through each piece: what it is, how to run it, and where the evidence is.

### Assistant pipeline: from question to answer

Building on Milestone 2's wearable ingestion and deterministic tools, the assistant now separates
request routing, evidence computation, answer writing and final checks. The diagram shows the
current implementation with the optional writer enabled; the LLM roles can share Qwen3-8B.

[![HealthOps assistant pipeline with input screening, routing, evidence preparation, bounded editing and final checks](docs/diagrams/healthops-assistant-pipeline-simple.svg)](docs/diagrams/healthops-assistant-pipeline-simple.svg)

[Download the PNG](docs/diagrams/healthops-assistant-pipeline-simple.png).

The Router asks for missing metrics or dates, or returns a fixed refusal for unsupported requests.
Ready requests enter a tool agent; Python enforces the confirmed scope and the authenticated
account, builds data cards, and verifies the submitted claims and coverage before the writer runs.
The `Unsupported` arrow ends the request without a data answer; it does not lead to the verified
template used for writer failures.

The main Milestone 3 additions to this answer pipeline are:

- **Python evidence preparation.** Python supplies readable durations, dates and source names
  (for example, HealthKit becomes Apple Health), plus first/last values, extrema, net changes and
  consecutive-day patterns. Missing, unusable and zero values stay distinct; gaps break continuous
  trends. These fields accompany the original evidence and IDs, so the writer can focus on selecting
  and explaining facts. See [`evidence_facts.py`](src/api-service/healthops/assistant/evidence_facts.py).
- **A bounded writer/editor path.** The writer receives the question and enriched evidence, without
  tool access. A Python draft checker can request one revision from the same model. Both first-draft
  and edited answers must pass the sensitive-output screen and response schema. Draft quality
  feedback is advisory: edited numbers, dates and evidence IDs are not checked a second time.
  Sensitive disclosure or an unusable response preserves the template without another model call. See
  [`orchestrator.py`](src/api-service/healthops/assistant/orchestrator.py) and
  [`narrative.py`](src/api-service/healthops/assistant/narrative.py).
- **Deterministic output formatting.** After required qualifications are appended, Python formats
  dates, evidence-backed durations and source names before the final guardrail. Explicit requests
  for seconds or ISO dates are respected; evidence IDs, code and URLs are preserved. Formatting
  changes presentation, not unsupported facts or conclusions. See
  [`output_format.py`](src/api-service/healthops/assistant/output_format.py).
- **Input and final guardrails.** Before routing, Python checks current and saved user messages for
  known instruction overrides, role spoofing, credential requests and access abuse. A script gate
  rejects unsupported writing systems; the Router also has an unsupported-language policy.
  After formatting, the final gate checks credential requests/leaks and protected prompt
  disclosure. The earlier draft checker still reports evidence, number/date and markup issues;
  these do not veto the edited answer. Source labels use Apple Health and Google Health while
  storage keys stay stable. Connector limitations appear once in the answer, not on another
  source's card. These bounded checks do not replace authorization or guarantee semantic correctness or
  resistance to every prompt injection. See the [guardrail contract](docs/assistant-guardrails.md).

The evidence-preparation, formatting and guardrail changes were deployed to both the synthetic
and personal Cloud Run APIs on November 12, 2026, with Writer enabled. Synthetic tests cover
missing-data handling, format overrides, blocked continuations, one-edit limits and template
fallback. Cloud checks confirmed authentication, input rejection and a complete synthetic
Writer answer; they do not establish resistance to every attack. Implementation and verification
commands are in the [API service README](src/api-service/README.md). See the
[cloud readiness record](docs/evidence/cloud-phone-readiness-2026-11-12.md) for deployment scope
and model availability limits.

### Training on Vertex AI, tracked in W&B

The training service (`src/model-training`) turns a synthetic data version into one row per user
per day (both devices' readings, the true value, context, rolling history), trains the models on
70 % of the users and scores them on held-out users: mean absolute error, whether the 90 % interval
keeps its promise, and whether the estimate sides with the more accurate device when the two
disagree. The same Docker image runs locally, in Compose and on Vertex AI.

Experiment tracking: every run logs its configuration, data version and manifest hash, split hash,
Git commit, training curves, test metrics, the structure-recovery table and the saved model as an
artifact to W&B project `healthops-m3`. The W&B key is stored in Secret Manager (`wandb-api-key`)
and handed to the job at submit time; it is never in Git.

```bash
make train-smoke                                   # local, 20 users, one minute: proves the pipeline
make train                                         # local, full data
make train-vertex                                  # Vertex AI custom job, CPU (n1-highcpu-16)
ACCELERATOR_TYPE=NVIDIA_L4 MACHINE_TYPE=g2-standard-4 MODELS=transformer make train-vertex   # GPU
```

`make train-vertex` builds the image with Cloud Build, pushes it to Artifact Registry, fills the
job template (`src/model-training/vertex/job.template.yaml`) and submits the job as the dedicated
service account `healthops-vertex-training`. The GPU image is the same Dockerfile with
`TORCH_VARIANT=cu132`, which swaps the locked CPU torch for the CUDA wheel of the same version.

Observed runs: three CPU jobs on 2026-10-31 (smoke, LightGBM, all three models) in
[docs/evidence/model-training-results.md](docs/evidence/model-training-results.md); the GPU
pipeline run of 2026-11-07 below. Headline result on 756 held-out users: LightGBM and the
Transformer tie and beat every rule baseline, with calibrated 90 % intervals; the Diffusion model
is not competitive at this budget. The Transformer is the model we carried forward and the one the
API serves to the assistant as the reconciliation tool ([docs/reconciliation.md](docs/reconciliation.md));
why, below.

#### Three models considered and justification for choosing Transformer

We did not pick a model first and justify it afterwards. Three model families with different
inductive biases were trained on the same prepared table, the same user split and the same seed,
and scored on the same 756 held-out users with the same four criteria: error of the median
estimate, whether the 90 % interval keeps its promise, how wide that interval is, and whether the
estimate sides with the more accurate device when the two disagree. The full tables are in
[docs/evidence/model-training-results.md](docs/evidence/model-training-results.md).

| Family | What it is | Result | Verdict |
|---|---|---|---|
| Gradient-boosted trees (LightGBM) | one booster per metric and quantile over one user-day row plus rolling 7/14/30-day history features | sleep 11.6 min, steps 1,032, resting HR 1.19 bpm; coverage 0.89 to 0.90; steps attribution 0.74 | strong, best calibrated, minutes to train |
| Transformer encoder | reads the last 14 days as a sequence, direct quantile heads | sleep 12.2 min, steps 998, resting HR 1.17 bpm; coverage 0.90 to 0.93; steps attribution 0.75 | tied with LightGBM, best on steps and heart rate |
| Conditional diffusion | generative model over truth and both devices, inpainting the truth, 50 samples per day | sleep 30.8 min, steps 1,682, resting HR 1.93 bpm; coverage 0.98 to 0.99 with intervals four to five times wider; attribution near chance | eliminated: worse than the rule baselines on sleep and steps, and it hedges instead of estimating |

The diffusion model was dropped on that evidence. Between the two that work, the numbers alone
are a tie: LightGBM is marginally better calibrated, the Transformer marginally more accurate on
steps and resting heart rate, and sleep and heart rate are at the noise floor of the synthetic
data for both. The decision to develop the Transformer rested on four reasons that the numbers do
not show:

1. **It is a time-series model, not a model of summary statistics.** The Transformer reads the
   last 14 days as an ordered sequence, each day with both devices' readings, their missingness
   masks and context, and attends across days. LightGBM sees one day plus a few fixed rolling
   averages (7, 14 and 30-day means and the past device gap), which collapse the history into
   summary numbers before the model ever sees it. Reconciling two devices is a question about how
   their readings move together over days, so the family that models the sequence is the natural
   fit, and it is the only one whose history length is a real, testable design choice: "how many
   days of history help?" is exactly what the Vertex AI pipeline asked (14 versus 30 days, the
   14-day window kept on the evidence). The same question cannot be put to LightGBM without
   redesigning its features.
2. **Steps is the one metric with room to improve**, since sleep and heart rate already sit at the
   noise floor, and the Transformer is the better of the two there, overall and for paired users.
3. **It extends to what the product wants next without changing architecture**: predicting
   tomorrow is the same model with the target shifted by one day; the LLM tool receives a window
   of days, which is the model's native input. Missing readings are handled by the per-day mask,
   not by imputation.
4. **It trains in about three minutes on one L4**, so the GPU path we built is used, and
   re-training on every new data version is cheap.

LightGBM stays in the repository as the calibrated baseline every Transformer run is compared
against. The Diffusion model stays as a documented negative result with its configuration, so the
comparison can be re-run if a GPU budget for it ever makes sense. The served model is the 14-day
Transformer, in the API and in the assistant's `reconcile` tool.

### The ML workflow: Vertex AI Pipelines on the GPU

`src/ml-workflow` defines a KFP pipeline of three stages, each a Vertex AI custom job running the
training image:

```text
prepare (n1-standard-8)            one row per user-day -> daily.parquet in the bucket
  -> train w14 (g2-standard-4 + L4) Transformer, 14-day context window
  -> train w30 (g2-standard-4 + L4) Transformer, 30-day context window, same everything else
    -> compare (n1-standard-8)     one table + a W&B comparison run
```

```bash
make pipeline IMAGE=<training image with TORCH_VARIANT=cu132> PIPELINE_ARGS="--smoke --users 200"   # cheap first run
make pipeline IMAGE=<same image> PIPELINE_ARGS="--region northamerica-northeast2"                    # the real run
```

The script compiles the pipeline, reads the W&B key from Secret Manager, submits the run and prints
its console link and output folder. Windows, model, users, machine and accelerator are parameters;
`--windows 14,21,30` trains three models. Training steps run one at a time to fit the project's
quota of one L4 per region (`--parallelism 2` when the quota allows).

**Run of record, 2026-11-07, Toronto (`northamerica-northeast2`), run id `20261107T231608Z`.**
All four steps succeeded in 25.6 minutes. The training steps ran on `g2-standard-4` machines with
one NVIDIA L4 each; W&B's system metrics report the L4 with 17 to 23 % average utilisation, and the
fit times (202 s and 167 s) are seven to sixteen times shorter than the same jobs on CPU
(1,428 s and 2,745 s). Full account, including the incident in which a first run silently trained on
CPU inside the GPU machines and how it was fixed:
[docs/evidence/pipeline-window-comparison.md](docs/evidence/pipeline-window-comparison.md).

**Why the 14-day window.** The two windows tie on sleep and resting heart rate; the 30-day model is
2 % worse on steps overall and 6 % worse for users with both devices, and its 90 % intervals
under-cover (0.84 to 0.89 against 0.91 to 0.94 for 14 days). A longer window also needs a month of
data before it is full. The decision rule was written down before the run (adopt 30 only if paired
users improve by more than 3 % without hurting short-history users or calibration) and the data did
not meet it. The 14-day window stays.

### Serverless deployment on Cloud Run

The FastAPI service runs on Cloud Run (`healthops-ms3-api`, `us-east4`) with a private Cloud SQL
PostgreSQL + pgvector database holding three synthetic accounts and the reference corpus, and a
dedicated GPU VM running the assistant's model (Qwen3-8B on Ollama). Build, deploy and redeploy:

```bash
gcloud builds submit src/api-service --config=src/deployment/cloud-run/cloudbuild.yaml --substitutions=_IMAGE=<image> ...
python3 src/deployment/cloud-run/deploy.py --config .local/cloud/run.json          # render
python3 src/deployment/cloud-run/deploy.py --config .local/cloud/run.json --apply  # apply
```

Exact commands, resources, identities, the synthetic seeding path and the lifecycle commands are in
[src/deployment/cloud-run/README.md](src/deployment/cloud-run/README.md). Access is protected by
Cloud Run IAM plus an application token; the README explains how to grant a reviewer
`roles/run.invoker`. Observed checks (readiness, IAM 403/401, cross-account isolation, tool calls,
a live assistant answer) are in [docs/evidence/cloud-run-synthetic.md](docs/evidence/cloud-run-synthetic.md).

### The API

Endpoints, input and output formats and example `curl` calls, local and on Cloud Run, are in
[src/api-service/README.md](src/api-service/README.md) ("Endpoints and example calls"); the full
contract is [docs/api-contract.md](docs/api-contract.md). Tests: unit tests in
`src/api-service/tests/` and the Compose `test` profile against an isolated synthetic database.

### Monitoring

| What | Where | How to read it |
|---|---|---|
| Training and pipeline jobs: stdout, errors, state, durations | Cloud Logging, per custom job | Vertex AI → Training → Custom jobs → job → *View logs*, or `gcloud ai custom-jobs stream-logs <job>` |
| Pipeline runs: per-step state, errors, lineage | Vertex AI → Pipelines → Runs | the run page links each step to its job and logs |
| Training curves, metrics, configs, model artifacts | W&B project `healthops-m3` | filter by group `pipeline-<version>-<run id>` |
| API requests and errors | Cloud Logging, Cloud Run service `healthops-ms3-api` | `gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="healthops-ms3-api"'` |
| API health at a glance: request rate by response class, p50/p95 latency, 5xx, instances, CPU and memory | Cloud Monitoring dashboard **HealthOps API (Cloud Run)**, defined in [src/deployment/monitoring/dashboard.json](src/deployment/monitoring/dashboard.json) | Monitoring → Dashboards; created with one `gcloud monitoring dashboards create` command |
| Server errors | Alerting policy "HealthOps API: server errors (5xx)", [src/deployment/monitoring/alert-5xx.json](src/deployment/monitoring/alert-5xx.json) | fires on any 5xx within five minutes; Monitoring → Alerting |
| Cost | Billing → Reports, filtered by this project | the model VM auto-stops after two hours; Cloud SQL bills continuously |

Commands and retention are in the "Monitoring and logs" section of
[src/ml-workflow/README.md](src/ml-workflow/README.md), in the Cloud Run README, and in
[src/deployment/monitoring/README.md](src/deployment/monitoring/README.md) for the dashboard and alert.

### Evidence and screenshots

[docs/screenshots/](docs/screenshots/README.md) lists the Milestone 3 captures: the W&B training run
and run group, the Vertex AI pipeline run, a training job's GPU spec and logs, and the deployed
service answering a request. The observed numbers behind them are in `docs/evidence/`.

## Milestone 3 deliverables, where to find each one

| Objective / deliverable (course page) | Where it is in this repository |
|---|---|
| 1. Experiment tracking (W&B) | Every training run logs config, curves, test metrics, structure table and the saved model to W&B project `healthops-m3` ([src/model-training/README.md](src/model-training/README.md), "Weights & Biases"); the key lives in Secret Manager, never in Git |
| 1. Serverless training on Vertex AI, logged and reproducible | `make train-vertex` (one custom job) and `make pipeline` (the pipeline); image built by Cloud Build; observed runs in [docs/evidence/model-training-results.md](docs/evidence/model-training-results.md) (CPU, three models) and [docs/evidence/pipeline-window-comparison.md](docs/evidence/pipeline-window-comparison.md) (GPU, Transformer 14 vs 30 days) |
| 1. GPU training | The training image has a CUDA build (`TORCH_VARIANT=cu132`); the pipeline's training steps ran on `g2-standard-4` + NVIDIA L4 in Toronto (quota approved in three regions). GPU use is evidenced by W&B system metrics and a 7 to 16 × speed-up over the same jobs on CPU: [docs/evidence/pipeline-window-comparison.md](docs/evidence/pipeline-window-comparison.md) |
| 1. Multi-GPU or distributed training | Not applicable: the largest model is a 64-wide, two-layer Transformer that trains on all 5,000 users in about three minutes on one L4, so a second GPU would add coordination cost without saving time. The pipeline runs windows as separate single-GPU jobs instead |
| 2. Serverless deployment (Cloud Run) | [src/deployment/cloud-run/README.md](src/deployment/cloud-run/README.md): Cloud Run API + private Cloud SQL + model VM, build and redeploy commands; evidence in [docs/evidence/cloud-run-synthetic.md](docs/evidence/cloud-run-synthetic.md). Access is IAM-protected; see "Access, logs and lifecycle" there for granting a reviewer |
| 3. ML workflow on Vertex AI Pipelines | [src/ml-workflow](src/ml-workflow/README.md): prepare → train per window (GPU) → compare, every step a custom job on the training image; `make pipeline`; tests compile the pipeline offline |
| 4. Production monitoring | Cloud Logging for every job, pipeline step and API request; a Cloud Monitoring dashboard (request rate, p50/p95 latency, 5xx, instances, CPU, memory) and a 5xx alerting policy defined as code in [src/deployment/monitoring/](src/deployment/monitoring/README.md); W&B for training curves and metrics. Commands and console paths in [src/ml-workflow/README.md](src/ml-workflow/README.md) and [src/deployment/cloud-run/README.md](src/deployment/cloud-run/README.md) |
| 5. Working, documented, tested API | The model's predictions: `GET /v1/tools/reconcile` and the assistant tool `reconcile_devices` ([docs/reconciliation.md](docs/reconciliation.md), code in `src/api-service/healthops/tools/reconcile.py`, tests `src/api-service/tests/test_reconcile*.py`, evaluation set `src/api-service/eval/assistant_reconcile.synthetic.jsonl`). All endpoints, formats and example calls: [src/api-service/README.md](src/api-service/README.md) and [docs/api-contract.md](docs/api-contract.md); unit and integration tests under `src/api-service/tests/` and the Compose `test` profile |
| README: reproduce training, deploy, run the pipeline, call the API | The three service READMEs above plus "Running the pipelines" and "Tests" below |
| Evidence: W&B run and deployed service responding | [docs/screenshots/](docs/screenshots/README.md) (Milestone 3 section) and the evidence files above |

## Milestone 2 deliverables, where to find each one

| Deliverable (course page) | Where it is in this repository |
|---|---|
| 1. Screenshot of running instances | [docs/screenshots/](docs/screenshots/README.md): local Compose stack, `make rag` run, API docs page, data pipeline `make run` |
| 1. Setup documentation | "Quick start on a new machine" and "Running the pipelines" below; [data/README.md](data/README.md); [src/frontend-app/HealthOpsUploader/README.md](src/frontend-app/HealthOpsUploader/README.md) |
| 2. Dockerfiles and build instructions | `src/<service>/Dockerfile` for api-service, synthea-generator, data-collector, data-processor, data-synthesizer; built by [docker-compose.yml](docker-compose.yml) (`make run`, `make rag` and `make app` pass `--build`; or `docker compose build`) |
| 2. `pyproject.toml` (uv) per container | `src/<service>/pyproject.toml` + `uv.lock` in each of the five service folders |
| 2. Compose and one-command run | [docker-compose.yml](docker-compose.yml), [Makefile](Makefile): `make all` (first-time setup, all three pipelines in order); one command per pipeline: `make run` (data), `make rag` (RAG), `make app` (application) |
| 2. Pipeline documentation and exact run instructions | "Running the pipelines", "Data pipeline and versioning" below; [data/README.md](data/README.md); the README in each `src/<service>/` |
| 2. Data/version tracking | DVC pointers and manifests under [data/](data/README.md) (`raw-v1`, `canonical-v0.1`, `synthetic-v0.1`); every data container logs its input and output versions |
| 2. Evidence the pipeline works end to end (logs + sample input → output) | [docs/evidence/](docs/evidence/README.md): a run log and a sample input → output for every container (API upload, replay and the three tools; RAG ingest; container test suite; data pipeline runs and one synthetic user from true daily state to device observations) |
| 3. Containerized RAG pipeline (chunking, vectorization, DB) | `rag-ingest` service in [docker-compose.yml](docker-compose.yml); code in [src/api-service/healthops/knowledge/](src/api-service/healthops/knowledge/); scripts in `src/api-service/scripts/knowledge/`; corpus manifest in [knowledge/](knowledge/README.md); migration `0004_reference_chunks` (pgvector) |
| 3. RAG design and usage documentation | "Reference library (RAG)" below; [knowledge/README.md](knowledge/README.md); [docs/api-contract.md](docs/api-contract.md) (tool and card contract) |
| 3. Logs of RAG pipeline runs | [docs/evidence/rag-ingest-run.log](docs/evidence/rag-ingest-run.log), [src/api-service/examples/rag-ingest-run.log](src/api-service/examples/rag-ingest-run.log) |
| 3. One end-to-end retrieval example | [docs/rag-retrieval-example.md](docs/rag-retrieval-example.md) (readable) and [src/api-service/examples/reference-lookup.synthetic.json](src/api-service/examples/reference-lookup.synthetic.json) (raw API response); evaluation in [src/api-service/eval/RESULTS.md](src/api-service/eval/RESULTS.md) |
| 5. Application mock-up / wireframe | [docs/app-mockup/wireframe.svg](docs/app-mockup/wireframe.svg) |
| 5. Minimal working app skeleton (UI + back end) | [docs/app-mockup/README.md](docs/app-mockup/README.md): Simulator screenshots of the three tabs against the local API, and the changes since the Milestone 1 design; code in [src/frontend-app/](src/frontend-app/README.md) and [src/api-service/](src/api-service/README.md) |
| Tests and checks | "Tests" below |

Design details: [API contract](docs/api-contract.md), [architecture](docs/architecture.md).

## Reproducing the earlier local data pipeline and self-hosted chat experiments

From nothing to a running system in six steps (macOS, Linux, or Windows with WSL 2 Ubuntu; on
Windows run every command in the Ubuntu terminal).

**1. Install the tools** (once per machine):

| Tool | macOS | Ubuntu / WSL |
|---|---|---|
| Docker with Compose v2 | [Docker Desktop](https://www.docker.com/products/docker-desktop/) | [Docker Engine](https://docs.docker.com/engine/install/ubuntu/), or Docker Desktop on Windows with WSL integration enabled |
| git, make, curl | `xcode-select --install` | `sudo apt-get update && sudo apt-get install -y git make curl` |
| [uv](https://docs.astral.sh/uv/) (Python and DVC) | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | same |
| [Ollama](https://ollama.com) (models on the host) | Ollama app | `docker run -d --name ollama --restart unless-stopped -p 11434:11434 -v ollama:/root/.ollama ollama/ollama` |

Containers reach Ollama at `host.docker.internal:11434`. The Docker variant on Linux and WSL
listens there by design (add `--gpus all` with an NVIDIA GPU); a native Linux install needs
`OLLAMA_HOST=0.0.0.0`.

**2. Pull the models** (`docker exec ollama ollama pull …` for the Docker variant):

```bash
ollama pull nomic-embed-text    # RAG embeddings (required)
ollama pull qwen3:8b            # the assistant (needed to ask questions)
ollama pull qwen3:4b            # only to build new data versions
```

**3. Get the code and access to the data.** Clone the `milestone4` branch and log in to Google
Cloud with an account that can read the team's data bucket (the data never goes into Git; see
[data/README.md](data/README.md)). Without cloud access, put a copy of the offline store
`healthops-dvc-store/` next to the repository folder and select it instead:

```bash
git clone -b milestone4 https://github.com/HuihanCui/ac215_Megatron.git
cd ac215_Megatron
gcloud auth application-default login   # bucket access; or, offline:
# tar -xf ../healthops-dvc-store.tar -C .. && uvx --from "dvc[gs]==3.67.1" dvc remote default --local local
```

**4. Build and start everything** (one command; about 2 GB of disk plus the Docker images):

```bash
cp .env.example .env
make all
```

**5. Check it.** `make all` ends with `API ready: http://127.0.0.1:8000/docs`. Then create a
local user and run the smoke test (upload, replay, history and the three tools):

```bash
curl -s http://127.0.0.1:8000/health/ready
cd src/api-service
PYTHONPATH=. uv run healthops create-user --name demo --output .local/demo-credentials.json
uv run python scripts/smoke.py
```

**6. Ask the assistant.** The API started by `make app` uses `qwen3:8b` on the host's Ollama
(`ASSISTANT_MODEL_BASE_URL` in `.env` points it elsewhere). Without Ollama the API still runs and
`POST /v1/assistant/ask` answers with status `model_error`.

Then ask through Swagger (`http://127.0.0.1:8000/docs`, paste the `token` from
`.local/demo-credentials.json` into **Authorize**) or the iOS app in the Simulator
([src/frontend-app/HealthOpsUploader/README.md](src/frontend-app/HealthOpsUploader/README.md)).

## Running the pipelines

Three containerized pipelines with different lifecycles. Each runs with one command from the
repository root; `make all` (step 4 above) runs all three in order.

| Pipeline | Command | What it runs | When to run it |
|---|---|---|---|
| Data | `make run` | synthea-generator → data-collector → data-processor → data-synthesizer: versioned raw, canonical and synthetic datasets with manifests | Only when the data or `configs/` change, under new version names in `.env`. On the committed versions it only checks their hashes and exits ("already built") |
| RAG | `make rag` | Fetch and verify the sources in `knowledge/sources.yaml`, chunk, embed with `nomic-embed-text`, store in pgvector | When `knowledge/sources.yaml` or `knowledge/own/` change; re-ingesting replaces each source's rows |
| Application | `make app` | PostgreSQL (pgvector), Alembic migrations and the API on `127.0.0.1:8000`; waits until `/health/ready` answers | Every time the system is used |

`make all` runs four steps and stops at the first failure:

1. `make dvc-pull` restores `raw-v1`, `canonical-v0.1` and `synthetic-v0.1` from the DVC remote,
   checked against the hashes in Git. Committed versions are pulled, not rebuilt: a rebuild under
   the same names is refused, and the LLM-written context would differ.
2. `make run`: each data container logs its versions and the Git commit, finds its version
   already built and exits with code 0.
3. `make rag` downloads missing sources, checks each sha256 and ingests 12 sources (570 chunks).
4. `make app` starts the API.

At run time only `make app` is needed: data versions are immutable and the RAG vectors persist
in the database volume. Stop with `docker compose stop` (never `down -v` unless you mean to erase
the database). Ports bind to 127.0.0.1 only; the database password in Compose is local-only.

There is no public registration: the operator CLI creates users and tokens (credential files are
written with mode `0600` under the ignored `.local/`). Tokens expire after 7 days by default;
`--days N` (1 to 90) issues a longer-lived token, for example for a reviewer:

```bash
cd src/api-service
PYTHONPATH=. uv run healthops issue-token --user-id <user-uuid> --output .local/renewed.json
PYTHONPATH=. uv run healthops issue-token --user-id <user-uuid> --output .local/reviewer.json --days 30
PYTHONPATH=. uv run healthops revoke-token --token-id <token-uuid>
```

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
  LLM[qwen3:4b, Ollama or vLLM<br/>required, one schedule per user] -.->|life events only| DS
  DS --> SYN[(synthetic-v0.1<br/>parquet)]
  RAW & CAN & SYN --> M[data/manifests/*.yaml<br/>hashes, configs, Git commit]
  RAW & CAN & SYN --> DVC[DVC remote<br/>.dvc pointers in Git]
```

| Container | Input version | Output version | What it does |
|---|---|---|---|
| `synthea-generator` | - | `raw-v1` (`synthea/`) | Runs Synthea v3.3.0 (pinned by SHA-256) for synthetic patients; settings in `configs/baseline.yaml` |
| `data-collector` | - | `raw-v1` | Downloads NetHealth and BIDSleep, verifies each file against the publisher's checksum, writes `data/manifests/raw-v1.yaml` |
| `data-processor` | `raw-v1` | `canonical-v0.1` | NetHealth -> provider `google_health`, BIDSleep -> provider `healthkit`; validated canonical rows in parquet |
| `data-synthesizer` | `canonical-v0.1` | `synthetic-v0.1` | Calibrates on canonical data and generates Apple Watch, Fitbit and paired synthetic users (5000 in `synthetic-v0.1`/`v0.2`; `configs/baseline.yaml` now sets 50,000 for the next version, with an LLM schedule for every user) |

Every data container logs its versions on start, e.g.
`[data-processor] INPUT_DATA_VERSION=raw-v1 OUTPUT_DATA_VERSION=canonical-v0.1 GIT_COMMIT=...`.
A finished version is immutable: rerunning with the same configuration skips it, and a changed
config without a new `OUTPUT_DATA_VERSION` stops with an error. To build and version new data:

```bash
# set new version names in .env, then (Ollama serving qwen3:4b):
make run                # = docker compose --profile data up --build --attach-dependencies data-synthesizer
make dvc-track          # dvc add each new version (+ description), then dvc push
git add data/manifests data/**/*.dvc && git commit
```

Sources and licences, the canonical schema, version naming and what each manifest records are in
[data/README.md](data/README.md); generator parameters are in `configs/`. The 50,000-user chain
(`raw-v2`, `canonical-v0.2`, `synthetic-v0.3`) runs the same four containers as Vertex AI custom
jobs on the team bucket, with the context LLM served by vLLM on a Cloud Run L4
([src/deployment/data-pipeline](src/deployment/data-pipeline/README.md),
[src/deployment/context-llm](src/deployment/context-llm/README.md)); first run 2026-11-28/29, recorded in
[docs/evidence/data-pipeline-cloud-20261128.md](docs/evidence/data-pipeline-cloud-20261128.md).

## Reference library (RAG)

```mermaid
flowchart LR
  M[knowledge/sources.yaml<br/>licence-checked manifest, sha256] --> F[fetch_sources.py<br/>download + verify]
  O[knowledge/own/*.md<br/>project notes] --> C
  F --> R[(src/api-service/.local/knowledge/raw<br/>never committed)] --> C[text.py<br/>HTML / PDF / Markdown / JSON extraction,<br/>chunks 400-1800 chars at sentence boundaries]
  C --> E[embeddings.py<br/>nomic-embed-text 768-d via Ollama /api/embed] --> V[(pgvector<br/>reference_chunks, HNSW cosine)]
  Q[question] --> T[lookup_reference tool<br/>project source filter before ranking] --> V
  T --> K[reference cards] --> A[verified answer:<br/>verbatim quote within the source's limit + link]
```

The active lookup searches project-owned documentation. The source filter is applied in
PostgreSQL before nearest-neighbor ranking, including on installations with legacy public
documents. Existing public chunks remain readable through historical citations.
Run `make rag` to index the project Markdown files. For Vertex deployments configure
`HEALTHOPS_KNOWLEDGE_EMBEDDING_BASE_URL` for the embedding service independently of the chat
model. The historical manifest and its fetcher remain available for reproducing prior evaluations.

## Application at run time

![HealthOps runtime application: iOS app, api-service, PostgreSQL, Ollama on the host, Google Health API](docs/diagrams/runtime-architecture.svg)

What runs when the system is used (`make app`), and what each block is responsible for:

- **iOS app** (`src/frontend-app/`): three tabs. *Setup* stores the operator-issued token,
  starts the Google consent flow and syncs HealthKit samples; *Overview* draws one chart per
  metric; *Ask* sends one question and shows the data cards with the verified answer. The app
  talks to its configured API with its bearer token (loopback for the simulator; an explicitly
  configured reachable API for a physical device); it never holds a Google OAuth token.
- **api-service** (`src/api-service/`, port 8000): one FastAPI process. Every route requires
  a bearer token and identity is taken from that token, never from the request body.
  *Ingestion* stores uploaded samples, deduplicates replays and rejects conflicting values.
  *Deterministic tools* compute daily statistics per metric in SQL, and a missing day stays
  missing rather than becoming zero. The *Google Health connector* exchanges the OAuth code
  on the server and syncs Fitbit data on demand.
- **Assistant** (inside api-service): one question becomes one answer in three steps. The model
  may only pick one of the deterministic tools or the reference lookup (1); the server runs it
  with the caller's identity and date range and builds the data cards (2); the server checks
  the generated explanation against those cards and returns its validation status (3).
  A generated explanation is not necessarily marked fully verified; inspect that status.
- **db** (port 5432): PostgreSQL 17 with pgvector holding health observations, users and
  tokens, Google connections and the `reference_chunks` table used by the RAG lookup.
  The one-shot **migrate** container applies the Alembic migrations before the API starts.
- **Ollama** (on the Mac, port 11434): `qwen3:8b` for chat and tool selection,
  `nomic-embed-text` for embeddings. Both are local open-weight models; no data leaves the machine
  except the Google Health sync that the user explicitly connects.
- **Google Health API** (external): the only external service, used through OAuth for Fitbit
  steps, resting heart rate, HRV and sleep.

## Tests

Strategy, levels, locations, CI steps and limits: [docs/testing.md](docs/testing.md). The short
version:

```bash
# API service: unit tests with coverage (database-backed tests skip without a test database):
cd src/api-service
uv run pytest -q tests --cov
uv run ruff check . && uv run ruff format --check .
cd ../..

# Everything for the API service, including integration tests and the system test, in
# Docker against an ephemeral PostgreSQL (the same image and migrations as the application):
docker compose --profile test build test
docker compose --profile test run --rm test

# Every other Python service, each with its coverage table:
for s in data-processor data-synthesizer data-collector synthea-generator model-training ml-workflow; do
  (cd src/$s && uv run pytest -q --cov)
done

# Repository policy, public-content check, and the iOS package (macOS with Xcode):
uv run --directory src/api-service pytest -q ../../scripts/tests
python3 scripts/check_public_content.py
(cd src/frontend-app/HealthOpsUploader && swift test)
```

CI runs service tests, exposed-API/browser integration, coverage gates and all eight Python
service image builds on every push and pull request ([workflow](.github/workflows/ci.yml)).
Native `swift test` runs separately on macOS. See the dated [coverage inventory](docs/evidence/ms5-coverage-20261126.md)
for current counts, uncovered modules, platform skips and linked GitHub results.

## Repository layout

```text
src/
  api-service/          FastAPI ingestion, tools, assistant, RAG lookup, operator CLI
    healthops/            Python package (knowledge/ = RAG chunking, embeddings, store)
    migrations/           PostgreSQL schema history (Alembic), incl. 0004 pgvector
    eval/                 Synthetic assistant evaluation sets and observed results
    examples/             Synthetic request and response examples, RAG run log
    scripts/              Smoke test, evaluation, synthetic seeding, RAG fetch + ingest
  web-frontend/         Browser demo: static UI, FastAPI gateway, unit and browser tests
  frontend-app/         iOS app: Swift package, SwiftUI app, XcodeGen project
  synthea-generator/    Synthetic patients (raw data version)
  data-collector/       Real dataset download and checksum verification (raw data version)
  data-processor/       Raw -> canonical parquet
  data-synthesizer/     Canonical -> hybrid synthetic cohort
  model-training/       Cross-device reconciliation models (LightGBM, Transformer, Diffusion), W&B, same image for Vertex AI
  ml-workflow/          Vertex AI Pipeline: prepare -> train -> validate/promote; reproducible synthetic artifacts
  deployment/           Isolated Kubernetes delivery, earlier Cloud Run/GPU tooling, monitoring
configs/                Synthetic generator configuration
data/                   README, manifests and DVC pointers; dataset contents live in DVC
knowledge/              RAG source manifest (licences, sha256) and the project's own notes
docs/                   Application design document, testing guide, API contract, architecture, runtime diagram, evidence, screenshots, mock-up, RAG example
scripts/                Publication check and DVC tracking helper
.github/workflows/      CI on push/PR; separately gated main-only application delivery and retraining
docker-compose.yml      Application, tests, RAG ingest (profile rag), data pipeline (profile data), training (profile train)
src/docker-compose.yml  Template entry point: includes the root stack with the same project name, services and volumes
Makefile                make all / run / rag / app / train-smoke / train / dvc-track / dvc-pull
```

Each `src/<service>/` follows the course template: `Dockerfile`, `pyproject.toml` + `uv.lock`,
`README.md`, source and `tests/` (the iOS app is built with Xcode, not a container). Template
folders without code (mcp-service, model-deploy) are not created.
Public files are English; run `python3 scripts/check_public_content.py` before committing, and
never commit `.env`, `.local/` or credentials.
