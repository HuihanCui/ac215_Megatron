# Data pipeline on Vertex AI

Builds a data version chain (`raw-v2` -> `canonical-v0.2` -> `synthetic-v0.3`, 50,000 users)
in the cloud instead of on a laptop: the four data containers run one after the other as Vertex
AI custom jobs that read and write the team bucket. The synthesize stage talks to the context
LLM service of [context-llm](../context-llm/README.md). Nothing here is provisioned
automatically: `run.sh` prints every command and refuses the billable ones without `--yes`.

Status: written from the Vertex AI and Cloud Build documentation and the existing training job
(`src/model-training/vertex/submit.sh`) on 2026-11-28; **no run has happened yet**. The first run
should follow the steps below in order and record what differs.

## Why this shape

| Choice | Reason |
|---|---|
| Vertex AI custom jobs, not Cloud Run Jobs | The repository already runs the training image this way (`submit.sh`, `job.template.yaml`); the job sees the bucket at `/gcs/<bucket>` and has a real boot disk, which Cloud Run jobs lack (Synthea exports every table to scratch before the three kept CSVs are moved; a Cloud Run job's file system is memory). Jobs may run for days. |
| One job per stage, same images as Compose | Each stage is the service's own `Dockerfile`, built by Cloud Build and tagged with the Git commit, exactly what `make run` builds locally. No new service, no code baked in twice. |
| `DATA_ROOT=/gcs/<bucket>/data` | The outputs land directly where `make train-vertex` and `make pipeline` read a version (`gs://<bucket>/data/synthetic/<version>/`), so the next step needs no copy. |
| `CONFIG_DIR=/gcs/<bucket>/configs/<commit>` | The containers mount `configs/` at run time locally; in the cloud the folder is synced to the bucket under the commit it was taken from, and the manifests record the hashes of the files used. |
| The LLM cache stays open | `llm_cache.jsonl` is appended once per answer on a stream that is kept open (one fsync per 500 answers). A bucket mount re-uploads the whole file on every close, which a close per answer would turn into tens of thousands of uploads of a growing file. |
| Versioning stays local | `fetch` copies the finished versions into `data/`; `make dvc-track` then adds them to DVC and pushes to the DVC remote (the same bucket, `healthops-dvc-store/`), and the `.dvc` pointers plus manifests are committed. DVC needs the Git checkout, so this step does not run in the job. |

## Files

| File | Purpose |
|---|---|
| `run.sh` | `check` (read-only), `configs`, `build --yes`, `render <stage>`, `submit <stage> --yes`, `wait <job>`, `all --yes`, `status`, `logs <job>`, `fetch`, `report` |
| `render_job.py` | The custom job spec of one stage from the environment (machine, disk, timeout, container env); refuses an unsafe or incomplete setting |
| `cloudbuild.yaml` | Cloud Build of one service image from its folder |
| `data-pipeline.env.example` | Template for `.local/cloud/data-pipeline.env` |

Stage defaults (override with `MACHINE_TYPE_<STAGE>`, `DISK_GB_<STAGE>` in the env file):

| Stage | Image | Machine | Disk | Output |
|---|---|---|---|---|
| `synthea` | `synthea-generator` | `n1-highmem-8` (`JAVA_TOOL_OPTIONS=-Xmx32g`) | 200 GB | `raw-v2/synthea/` (50,000 patients) |
| `collect` | `data-collector` | `n1-standard-4` | 100 GB | `raw-v2/{nethealth,bidsleep}/` + manifest |
| `process` | `data-processor` | `n1-highmem-4` | 100 GB | `canonical-v0.2/` + manifest |
| `synthesize` | `data-synthesizer` | `n1-highmem-8` | 100 GB | `synthetic-v0.3/` + manifest |

## Procedure

From the repository root, with `gcloud` logged into the project. The project setup of the
training job (APIs, Artifact Registry repository `healthops`, the two service accounts and their
roles) is the same and is described in
[src/model-training/README.md](../../model-training/README.md#serverless-training-on-vertex-ai).

```bash
cp src/deployment/data-pipeline/data-pipeline.env.example .local/cloud/data-pipeline.env
# fill in PROJECT, BUCKET, SERVICE_ACCOUNT; leave CONTEXT_LLM_* empty to take them from context-llm
src/deployment/data-pipeline/run.sh check            # account, APIs, bucket, images, LLM endpoint
src/deployment/data-pipeline/run.sh configs          # configs/ -> gs://<bucket>/configs/<commit>/
src/deployment/data-pipeline/run.sh build --yes      # four Cloud Builds (cents), skipped if present
src/deployment/data-pipeline/run.sh render synthesize   # the job spec, nothing submitted
```

Then either every stage in order, each waiting for the previous one:

```bash
src/deployment/data-pipeline/run.sh all --yes
```

or one at a time, which is what the first run should do:

```bash
src/deployment/data-pipeline/run.sh submit synthea --yes
src/deployment/data-pipeline/run.sh logs healthops-data-synthea-raw-v2-<stamp>    # streams until it ends
src/deployment/data-pipeline/run.sh submit collect --yes      # and so on: process, synthesize
src/deployment/data-pipeline/run.sh status
```

The synthesize stage needs the context LLM service running (`context-llm/deploy.sh status`
shows Ready) and `uv run context-llm-check --sample 96` passed from the laptop first. Submitted
job names are appended to `.local/cloud/data-pipeline.jobs`.

Afterwards:

```bash
src/deployment/data-pipeline/run.sh fetch             # bucket -> data/ (raw-v2, canonical-v0.2, synthetic-v0.3)
make dvc-track                                        # dvc add + push, .dvc pointers with the manifest hash
src/deployment/data-pipeline/run.sh report            # docs/evidence/synthetic-v0.3-checks.md
git add data/manifests data/raw/raw-v2.dvc data/processed/canonical/canonical-v0.2.dvc data/synthetic/synthetic-v0.3.dvc docs/evidence
src/deployment/context-llm/deploy.sh delete --yes     # the GPU service bills until deleted
```

`report` runs `uv run synthetic-report` in `src/data-synthesizer/`: schedule diversity (events
per user, distinct names, template reuse), context distribution over user-days, the share of
days without a value per provider and metric, planned missingness events per user next to
`synthetic-v0.2`, mean applied device bias next to `v0.2`, and the residual check of the bias
layer (Fitbit resting heart rate: observation minus latent minus recorded bias is zero-mean
noise). The offline bias regression tests are `src/data-synthesizer/tests/test_device_bias.py`.

## What is not verified yet

- That the service images run unchanged under Vertex (they run as root there; locally Compose
  maps the host user) and that a 50,000-patient Synthea run fits the 32 GB heap and 200 GB disk
  (5000 patients took several minutes locally; the time for 50,000 is unknown).
- Write behaviour of parquet and CSV files on the `/gcs` mount (Cloud Storage FUSE stages writes
  on the boot disk and uploads on close); the training job only ever wrote small files there.
- The run time of the synthesize stage: the LLM part is what `context-llm-check --sample`
  measures; the generation after it took about 2.5 minutes per 5000 users locally.
- Costs: n1-highmem-8 is about half a dollar per hour; the four stages together should stay
  under a few dollars plus the GPU service's hours. Read the prices in the console before the run.
- A failed synthesize job keeps its partial outputs in the bucket; a resubmit of the same version
  replays the cached LLM answers (`llm_cache.jsonl`) and regenerates the rest. If the manifest was
  written, the version is finished and a resubmit does nothing.
