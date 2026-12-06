# ML Workflow: Vertex AI Pipeline

One pipeline that prepares the training table, trains the Transformer once per context window
on a GPU, and compares the windows in a single table and W&B run. Every step is a
Vertex AI custom job running the `model-training` image, so the pipeline executes the same
code as `make train` locally and `make train-vertex` for a single job.

```text
prepare (n1-standard-8, CPU)            healthops-train --prepare-only
   └─> train w14 (g2-standard-4 + L4)   healthops-train --prepared ... --config '{"transformer":{"window":14}}'
   └─> train w30 (g2-standard-4 + L4)   healthops-train --prepared ... --config '{"transformer":{"window":30}}'
         └─> compare (CPU)              healthops-compare --run w14=... --run w30=...
```

| | |
|---|---|
| Definition | `pipeline/pipeline.py` (KFP v2 + Google Cloud Pipeline Components `CustomTrainingJobOp`) |
| Submit | `pipeline/submit.py` (`healthops-pipeline`), `make pipeline` from the repository root |
| Data in | `gs://<bucket>/data/synthetic/<version>/` (plain copy of the DVC version, mounted at `/gcs/<bucket>/data`) |
| Data out | `gs://<bucket>/pipelines/runs/<run_id>/{prepared, w14, w30, comparison}/` |
| Tracking | W&B project `healthops-m3`, group `pipeline-<version>-<run_id>`; runs `transformer-w14-*`, `transformer-w30-*`, `compare-transformer-w14-w30-*` |
| Identity | jobs run as `healthops-vertex-training@<project>.iam.gserviceaccount.com` |

Parameters (all have defaults; see `healthops-pipeline --help`): data version, windows
(`14,30`), model, users subset, smoke, machine and accelerator types, W&B project.
The window list is a pipeline parameter, so `--windows 14,21,30` trains three models in parallel.

## Prerequisites

The one-time project setup in [model-training/README.md](../model-training/README.md)
(APIs, Artifact Registry, W&B secret, plain data copy, service accounts) plus:

```bash
gcloud services enable aiplatform.googleapis.com --project=ac215-project-509705   # Pipelines use the same API
# Pipelines record lineage in Vertex ML Metadata as the job service account, which therefore
# needs roles/aiplatform.user on the project (bucket access alone is enough for plain custom jobs).
gcloud projects add-iam-policy-binding ac215-project-509705 \
  --member="serviceAccount:healthops-vertex-training@ac215-project-509705.iam.gserviceaccount.com" \
  --role="roles/aiplatform.user" --condition=None
```

At submit time the SDK prints a traceback saying the output bucket "does not belong to project"
and then creates the job anyway: it compares the project ID with the project number. The
`submitted ...` line that follows is the real outcome.

The GPU image. The training image is built with CPU torch by default; the pipeline's training
steps need the CUDA build (`TORCH_VARIANT=cu132`, about 3 GB larger). From the repository root:

```bash
IMAGE=us-east4-docker.pkg.dev/ac215-project-509705/healthops/model-training:$(git rev-parse --short HEAD)-cu132
gcloud builds submit src/model-training \
  --config=src/model-training/vertex/cloudbuild.yaml \
  --substitutions=_IMAGE=$IMAGE,_TORCH_VARIANT=cu132 \
  --service-account=projects/ac215-project-509705/serviceAccounts/healthops-build@ac215-project-509705.iam.gserviceaccount.com \
  --project=ac215-project-509705
```

The Vertex AI training quota `CustomModelTrainingL4GPUsPerProjectPerRegion` in `us-east4` must be
at least 1 (approved for this project on 2026-11-07). By default the training steps run one at a
time (`--parallelism 1`), which fits that quota; with a quota of 2 or more, `--parallelism 2`
trains both windows at the same time.

## Running

In this folder, `uv sync`, then from the repository root with `gcloud auth application-default
login` done (the submit script uses Application Default Credentials):

```bash
# 1. compile only: writes pipeline.json, no cloud call (also what the tests do)
uv run --directory src/ml-workflow healthops-pipeline --compile-only --out .local/pipeline.json

# 2. cheap first run: 200 users, tiny model settings, proves the GPU path end to end
IMAGE=$IMAGE make pipeline PIPELINE_ARGS="--smoke --users 200"

# 3. the real run: all users, windows 14 and 30
IMAGE=$IMAGE make pipeline

# CPU-only variant (the cpu image tag, no accelerator): slower, no GPU quota or capacity needed
IMAGE=${IMAGE%-cu132}-cpu make pipeline PIPELINE_ARGS="--accelerator-type none --machine-type n1-highcpu-16"
```

`make pipeline` is `uv run --directory src/ml-workflow healthops-pipeline --image $IMAGE
$PIPELINE_ARGS`. The script prints the run's console link and the output folder. With `--wait`
it blocks until the run finishes. Direct `gcloud` equivalents are not needed: the compiled
`pipeline.json` can also be submitted from the console (Vertex AI → Pipelines → Create run).

## Reading the results

```bash
RUN=<run_id printed at submit>
gsutil cat gs://ac215-project-509705-healthops-data/pipelines/runs/$RUN/comparison/COMPARISON.md
gsutil cat gs://ac215-project-509705-healthops-data/pipelines/runs/$RUN/w14/RESULTS.md
gsutil cat gs://ac215-project-509705-healthops-data/pipelines/runs/$RUN/w30/RESULTS.md
```

`COMPARISON.md` has, per window: test MAE, 90 % coverage and width by metric; the same by
cohort (paired, Apple Watch only, Fitbit only) and by history length; paired attribution; the
rule baselines; each run's configuration and W&B link. The decision rule for the window:
adopt the longer one only if paired users improve without short-history users getting worse.

## Observed run (2026-11-07)

Run of record `healthops-reconciliation-training-20261107t231608z` in `northamerica-northeast2`,
image `74f8f6e-cu132`: prepare 8.0 min, train w14 4.4 min (fit 202 s) and train w30 3.8 min
(fit 167 s) on `g2-standard-4` + NVIDIA L4, compare 40 s; all steps succeeded. W&B system metrics
report the L4 at 17 to 23 % average utilisation; the same jobs on CPU took 1,428 s and 2,745 s.
The two windows tie on sleep and resting heart rate, the 30-day model is worse on steps and
under-covers, and the 14-day window is kept. Tables, decision rule, GPU evidence and the CPU-fallback
incident of the first full run: [docs/evidence/pipeline-window-comparison.md](../../docs/evidence/pipeline-window-comparison.md).
Smoke runs the same day: `20261107T195526Z` (CPU, `us-east4`), `20261107T200632Z` and
`20261107T223548Z` (GPU, Toronto).

## Observed run on synthetic-v0.3 (2026-11-29)

Run `20261129T221845Z` in `northamerica-northeast2`, image `681a9c0-cu132`, all 50,000 users,
window 14: prepare 8 min on `n1-highmem-16` (the version is first copied to local disk, see
model-training), train 41 min on `g2-standard-8` + L4, compare 2 min; the gate accepted the
candidate against the re-evaluated champion (new MAE 12.30 min / 938 steps / 1.17 bpm versus
12.69 / 957 / 1.19 on the same validation users). The gate step inside the pipeline crashed
because the champion folder of 2026-11-07 has no `serving.json`; `--champion-bundle` must point
at a bundle folder with `serving.json`, `meta.json` and `transformer.pt` (one was assembled at
`gs://<bucket>/pipelines/champions/20261107T231608Z-w14/`), and the gate was rerun alone.
Details: [docs/evidence/retrain-synthetic-v0.3-20261129.md](../../docs/evidence/retrain-synthetic-v0.3-20261129.md).

## Monitoring and logs

- **Pipeline run**: Vertex AI → Pipelines → Runs (`https://console.cloud.google.com/vertex-ai/pipelines/runs?project=ac215-project-509705`).
  Each step shows its state, duration, the custom job it created and a link to its logs.
- **Step logs** (Cloud Logging): every custom job writes its stdout/stderr, including the
  `healthops-train` progress lines (prepare counts, epochs, MAE per model) to Cloud Logging.
  From the console: Vertex AI → Training → Custom jobs → the job → *View logs*. From a terminal:

  ```bash
  gcloud ai custom-jobs list --region=us-east4 --project=ac215-project-509705 \
    --filter="displayName~train-transformer" --format="table(displayName,state,createTime)"
  gcloud ai custom-jobs stream-logs <job id> --region=us-east4 --project=ac215-project-509705
  # Logs Explorer query for one job (the console's "View logs" opens the same):
  #   resource.labels.job_id="<numeric job id>"
  gcloud logging read 'resource.labels.job_id="<numeric job id>"' \
    --project=ac215-project-509705 --limit=100 --format="value(timestamp,jsonPayload.message)"
  ```

  The program's own lines (`healthops-train: ...`, the result rows, `done in <n>s`) are logged by
  the worker as `workerpool0-0`; the service's provisioning and teardown lines sit beside them.

- **Training curves and metrics**: W&B project `healthops-m3`; filter by the group
  `pipeline-<version>-<run_id>`. Each training run logs the loss per epoch, the test metrics,
  the structure-recovery table and the saved model as an artifact; the compare run holds the
  three comparison tables.
- **Errors**: a failed step marks the pipeline run failed; the step's logs show the Python
  traceback. Cloud Logging keeps job logs for 30 days; the bucket keeps outputs until deleted.
- **Cost**: each GPU step runs on `g2-standard-4` (about $0.80 per hour); prepare and compare
  run on `n1-standard-8` for a few minutes.

## Tests

```bash
uv run pytest -q          # compiles the pipeline and checks its graph, GPU spec and the submit CLI
uv run ruff check . && uv run ruff format --check .
```

The tests never contact the cloud. They do not prove that a run succeeds; that is what the
smoke run (step 2 above) is for.

## Limits

- The W&B key is passed to the jobs as an environment variable, visible to project editors in
  the job specs (same as `vertex/submit.sh`). Reading it inside the container would be stricter.
  Online tracking requires a non-empty key and uses its default W&B entity.
  `--tracking disabled` omits the secret entirely for keyless automated runs.
- Steps exchange data through GCS paths, not KFP artifacts, so the Vertex lineage view shows
  the custom jobs but not typed datasets/models.
- The pipeline trains one model family per run (`--model`); LightGBM and Diffusion remain
  available through `make train-vertex`.

## Milestone 5 validation gate

The graph now ends with `validate promotion` after `compare windows`. Comparison uses
structured `--run-root` arguments rather than a generated shell command. The gate runs the
training image's `healthops-promote` entry point on a CPU worker and writes
`runs/<run_id>/promotion/`. The step fails with exit code 2 when every candidate is rejected;
a smoke pipeline therefore intentionally cannot produce an approved serving release.
See [the versioned promotion contract](../model-training/training/PROMOTION.md).

A clean full Git SHA, synthetic manifest/split hashes and validation-only thresholds are
required. `--champion-bundle` supplies immutable incumbent weights that the gate re-evaluates on the new validation
split. Step 32 Writer weights remain independently pinned and are not retrained by this graph.

Compilation, trigger decisions, champion re-evaluation and bundle/release controls have local
tests. The automatic workflow is implemented but disabled; no new cloud training or automatic
model deployment is claimed. See the [local full-data evaluation](../../docs/evidence/reconciliation-local-20261126.md).

## Container and keyless tracking mode

The workflow package now has its own runnable image. Its default command only compiles the
pipeline and cannot start a billable job:

```sh
docker build -t healthops-ml-workflow:local src/ml-workflow
docker run --rm healthops-ml-workflow:local
```

Use `--tracking disabled` to compile/submit without reading a W&B secret. This leaves metrics,
model artifacts and Cloud Logging intact while omitting the W&B key from all worker environments.
The existing `online` default preserves opt-in W&B behavior for established training runs.
Runtime cloud identity is supplied externally; credentials and local datasets are never copied
into the image. A container compilation run is not cloud execution evidence.


## Automated candidate trigger (disabled until approved)

`.github/workflows/retrain.yml` starts in one of two ways: by hand (`workflow_dispatch` on
`main`, with an optional registered `synthetic-v*` data version; empty means the newest
registered one, an unregistered name is refused before anything is submitted), or from a
successful CI push run on main from this repository that changed reconciliation code or
registered a dataset. Starting is the only manual step: training, the validation gate, the
candidate build and the guarded rollout follow without a person, and the gate's verdict against
the promotion policy decides the replacement ([criteria](../../docs/model-replacement.md)).
Repository variable `MS5_ML_ENABLED=true` is a separate opt-in from application delivery and
requires its own training budget/identity approval. The two-hour application validation plan
does not authorize Vertex training jobs. The workflow has not been enabled or run remotely.

The change detector compares the tested SHA to the previous successful main CI SHA, covering
multiple commits in one push. Stale completions are skipped. A truncated GitHub diff triggers
conservatively. Reconciliation Python/policy/build changes or newly registered synthetic DVC
pointers/manifests select the newest numeric synthetic version (0.10 follows 0.2). Unrelated
frontend/docs and Writer-DPO code changes do not launch reconciliation training. Dataset
registration requires both the DVC pointer and matching versioned manifest in Git; underlying
objects must already exist under the synthetic data prefix in the configured bucket.

The training job selects a matching CPU or CUDA image, then submits the existing four-stage Vertex graph
with disabled W&B tracking and sequential windows 14/30, then waits for its validation gate.
Each custom job requests a 3600-second runtime limit. The pinned component launcher removes
`max_wait_duration` under STANDARD scheduling, so the previous 600-second queue bound was not
enforced. Queue time is not bounded by that setting.

The workflow now also uses `--wait-timeout-seconds 5400`: after submission, monotonic elapsed
time bounds its polling loop, including time spent waiting for workers. Each state RPC has at
most a 20-second timeout with SDK retries disabled. Transient observation failures re-poll the
same job; they never launch a replacement. At the deadline the client requests cancellation of
that exact PipelineJob and fails the workflow, preventing promotion. Failed/cancelled jobs are
also failures. The default CLI value is 0 (legacy unbounded waiting); a nonzero value requires
`--wait` and must be 60..7200 seconds.

[Cancellation](https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/rest/v1/projects.locations.pipelineJobs/cancel)
is asynchronous and best-effort, not proof of stopped billing. RPC failure is
reported, and interruption or loss of the submitting process can prevent the request entirely.
The session operator must still verify the PipelineJob and its child CustomJobs are terminal
before teardown. Neither the workflow's 180-minute timeout nor this 90-minute submission-side
wait includes earlier image builds or replaces the separate cloud-session cleanup deadline.
Cloud execution of either hardware profile and cancellation still need validation.

Configure the `ms5-training` environment with `MS5_ML_REGION`, `MS5_ML_BUCKET`,
`MS5_ML_SUBMIT_SERVICE_ACCOUNT` and `MS5_ML_WORKER_SERVICE_ACCOUNT`, plus the approved project,
registry and federation variables. The submit identity needs only pipeline/custom-job execution
and permission to use the dedicated worker identity. The worker reads synthetic dataset objects
and writes new `pipelines/runs/ms5-*` outputs, with no personal-data or Secret Manager access.

### Explicit training hardware

`MS5_ML_PROFILE` in the `ms5-training` environment selects one fixed configuration before
cloud authentication. An unset value defaults to `cpu`; unknown values fail without submitting
anything. This setting does not enable the workflow or authorize spending.

| Profile | Image runtime | Training worker | Prepare/compare/gate worker |
| --- | --- | --- | --- |
| `cpu` | Locked CPU Torch | `n1-standard-4`, no accelerator | `n1-standard-4` |
| `l4` | Same Torch version with `cu132` | `g2-standard-4`, one NVIDIA L4 | `n1-standard-8` |

`pipeline/profiles.py` emits the image build argument and submit environment from the same
profile, preventing a CPU image/GPU allocation mismatch in this workflow. Both use the complete
registered dataset, unchanged quality policy and sequential 14/30 windows. Only reconciliation
training is affected; the separate Step 32 Writer model server is unchanged. The existing CLI
still supports explicit machine/accelerator parameters for separately approved experiments.
Local full-data CPU acceptance supports trying the CPU profile; it does not predict Vertex
runtime or prove a remote run. All jobs, including CPU jobs, still require approved resources.

## Controlled model rollout (implemented, not enabled)

`MS5_ML_DEPLOY_ENABLED=true` separately enables the `promote` job after a successful gate.
Before training, `champion_snapshot.py` reads only the synthetic namespace and API deployment
metadata, verifies the approved cluster UID, and records the active artifact SHA and immutable
GCS bundle URI. The gate re-evaluates that incumbent on the new validation split. It never
reuses old-data accuracy as the comparison for new data.

The promotion job rechecks that the tested commit is still main, downloads exactly four bundle
files, and runs `pipeline/artifacts.py` to verify policy, provenance, selection and checksums.
The API image build loads those weights through the serving implementation. Both API and
frontend images use immutable digests. `release.py` checks that the incumbent still matches
the snapshot, applies migrations, replaces the API Pod template atomically, and verifies a
synthetic HTTP reconciliation response plus a complete Step 32 Writer answer. Failure restores
the old images and model template; database migrations are never downgraded.

The accepted API image also serves as a pinned init container. It copies model files into a
per-Pod volume which the API mounts read-only. A later code-only release changes the API image
while retaining that init image, so it cannot accidentally erase the accepted model. Application
and model deliveries share the `ms5-synthetic-release` concurrency group.

The workflow requires a separate `MS5_ML_WIF_PROVIDER` restricted to this repository's main
branch, the `workflow_run` and `workflow_dispatch` events and the exact `retrain.yml` workflow
reference. The existing course CD provider
trusts only `cd.yml` and cannot authorize retraining. The build identity needs registry write
and read access only to the approved candidate-output prefix. The submit identity needs the
approved Vertex permissions and permission to use the worker; the worker needs synthetic-input
read and isolated pipeline-output read/write, including the active champion bundle. The deploy
identity retains namespace-scoped Kubernetes rights and pinned-cluster access. No credentials
are embedded in artifacts or images. These new grants and paid training are **not configured or
approved** by the earlier application-only validation.

All enable flags remain unset. Controlled fixtures verify stale-champion rejection, tampering
and rollback. A dirty-source full-data run was rejected; a fresh clean-source run was accepted
and deployed into local kind, with actual model identity/Writer checks, code-only retention
and rollback. See the [local evidence](../../docs/evidence/reconciliation-local-20261126.md).
An automatically trained and deployed cloud model remains an acceptance criterion.
