# Context LLM on a Cloud Run GPU

The data-synthesizer asks an LLM for one life-event schedule per synthetic user. For
`synthetic-v0.3` (50,000 users) that LLM is `Qwen/Qwen3-4B-Instruct-2507` served by vLLM on
one NVIDIA L4 in Cloud Run, reached through its OpenAI-compatible API with JSON-schema
constrained output. The service exists only while a version is generated and is deleted
afterwards. Nothing here is provisioned automatically: `deploy.sh` prints every command and
refuses the billable ones without `--yes`.

Status: the Cloud Run path was attempted on 2026-11-28 and stopped at the project's missing
GPU quota (see the table); the service was then run on a Compute Engine L4 VM in Toronto with
`vm.sh` (below) and generated the 50,000 schedules of `synthetic-v0.3`: Ready 10 minutes after
`create`, about 1 valid schedule per second at 64 requests in flight, 0 failures. Details and
measurements: [docs/evidence/data-pipeline-cloud-20261128.md](../../../docs/evidence/data-pipeline-cloud-20261128.md).

## Why this shape

| Choice | Reason |
|---|---|
| Cloud Run instead of the GPU VM | A 1-GPU Compute Engine quota does not limit Cloud Run: the first deployment with `nvidia-l4` in a region is granted its own quota of 3 GPUs (zonal redundancy off). No disk, no SSH, deleted in one command. |
| `Qwen/Qwen3-4B-Instruct-2507` | The 4B Qwen3 generation that never emits `<think>` blocks, so every answer is the JSON the schema asks for. The hybrid `Qwen/Qwen3-4B` also works with the thinking switch the client sends. |
| Own service account | The project's default compute service account was deleted; Cloud Run assigns it to any service created without `--service-account`, and the create then fails with a bare 503 ("Deadline expired before operation could complete" in the audit log; the v2 API says `iam.serviceaccounts.actAs` denied on it). Observed 2026-11-28 in us-central1 and us-east4, also for Google's hello image without a GPU. `deploy.sh account` creates `healthops-context-llm@<project>` and grants it `objectAdmin` on the cache bucket. |
| `GPU_ZONAL_REDUNDANCY` | The first deploy on 2026-11-28 was refused with "You do not have quota for using GPUs without zonal redundancy": the automatic grant of 3 did not happen for this project. The switch tries the other quota kind; otherwise request quota at g.co/cloudrun/gpu-quota (Cloud Run, "GPU allocation" rows for the region). |
| vLLM `--api-key` + `--allow-unauthenticated` | The synthesizer's HTTP client sends a static bearer token; Cloud Run IAM identity tokens expire after an hour, shorter than the run. `/health` stays open, `/v1/*` require the key. |
| `--min-instances 1`, `--max-instances 1` | One warm instance for the whole run (no cold start mid-run, no second GPU). Billing runs until `delete`. |
| `--concurrency 64` = `--max-num-seqs 64` | Cloud Run's advice for vLLM. The synthesizer sends 48 requests at a time (`llm.concurrency`). |
| `--max-model-len 8192` | Prompt about 350 tokens, answer at most 3000; the rest of the 24 GB is KV cache for the batch. |
| Startup probe on `/health`, up to 25 min | The image downloads about 8 GB of weights at start (or reads them from the bucket volume); GPU services may take up to 1800 s to start. |

## Toronto: the same service on a Compute Engine VM (`vm.sh`)

Cloud Run offers GPUs in five regions only (us-central1, us-east4, europe-west1,
europe-west4, asia-southeast1); Toronto (`northamerica-northeast2`) is not one of them, but
Compute Engine has L4 GPUs there (`g2-standard-4`, zones a and b). `vm.sh` runs the identical
vLLM container on such a VM: `create --yes` starts a Deep Learning VM image (NVIDIA driver and
container toolkit preinstalled) whose startup script `vm-startup.sh` installs Docker Engine
and runs the container with the same image, model, API key and port, reading them from the
instance metadata. `url` is `http://<external ip>:8000`; `probe`, `status`, `logs` (serial
console, no SSH) and `delete --yes` mirror `deploy.sh`. The VM stops itself after `VM_MAX_RUN`
(12 h) as a guard; a stopped VM still bills its disk, so `delete` it after the run.

Differences from the Cloud Run service: plain HTTP (the bearer key travels unencrypted; the
key is created for this run and protects only this model endpoint), the weights cache lives
on the boot disk instead of the bucket, and the Compute Engine quotas `NVIDIA_L4_GPUS` (region)
and `GPUS_ALL_REGIONS` apply. The data pipeline's `run.sh` takes the URL from `vm.sh url` when
no Cloud Run service exists. Run on 2026-11-28/29 for `synthetic-v0.3`; the VM stop was set to
36 h for the 17-hour job.

```bash
src/deployment/context-llm/vm.sh check          # quotas, image, machine type, network (read-only)
src/deployment/context-llm/vm.sh create --yes   # firewall rule for port 8000 + the VM
src/deployment/context-llm/vm.sh logs           # startup progress; repeat until "vLLM container started"
src/deployment/context-llm/vm.sh probe          # /health and /v1/models with the key (weights: 10-20 min)
src/deployment/context-llm/vm.sh delete --yes   # after the data version is built
```

## Files

| File | Purpose |
|---|---|
| `deploy.sh` | `check` (read-only), `account`, `deploy --yes`, `url`, `probe`, `status`, `logs`, `delete --yes` |
| `context-llm.env.example` | Template for `.local/cloud/context-llm.env` (project, region, model, image, API key, optional bucket, service account, VM settings) |
| `vm.sh`, `vm-startup.sh` | The same service on a Compute Engine L4 VM (Toronto): `check`, `firewall`, `create --yes`, `url`, `probe`, `status`, `logs`, `delete --yes` |

The client side is `src/data-synthesizer/synthesizer/context.py` (`LLMClient`, backend
`openai_compatible`) and the check command `uv run context-llm-check` in `src/data-synthesizer/`.

## Procedure

Run from the repository root on a machine with `gcloud` logged into the project.

```bash
cp src/deployment/context-llm/context-llm.env.example .local/cloud/context-llm.env
# fill in PROJECT; API_KEY=$(openssl rand -hex 24); optionally HF_BUCKET=<existing bucket>
src/deployment/context-llm/deploy.sh check          # account, APIs, GPU quota (read-only)
src/deployment/context-llm/deploy.sh account        # the service's own service account (+ bucket access)
src/deployment/context-llm/deploy.sh deploy --yes   # creates the service; wait for the URL
src/deployment/context-llm/deploy.sh status         # Ready = True once the model is loaded
src/deployment/context-llm/deploy.sh probe          # /health and /v1/models with the key
```

Then, on the machine that runs the synthesizer (the one with Docker and the data), in `.env`:

```bash
CONTEXT_LLM_BASE_URL=https://<service url from deploy.sh url>
CONTEXT_LLM_API_KEY=<the API_KEY value>
CONTEXT_LLM_CONCURRENCY=48
```

and check the endpoint with the real prompts, schema and client before any full build:

```bash
cd src/data-synthesizer
set -a; source ../../.env; set +a
uv run context-llm-check                 # probe + one schedule
uv run context-llm-check --sample 96     # 96 distinct schedules at 48 in flight, timed
```

The second command prints the measured wall time and the resulting estimate for 50,000 users.
That number, not the figure in any plan, decides whether the full run fits the budget.

The build itself runs in the cloud as well: [data-pipeline/README.md](../data-pipeline/README.md)
submits the synthesize stage as a Vertex AI custom job that reads the service URL from
`deploy.sh url` and the key from `.local/cloud/context-llm.env`.

After the data version is built and pushed to DVC:

```bash
src/deployment/context-llm/deploy.sh delete --yes
```

## What is not verified yet

- Startup time of the pinned image with the weights fetched from Hugging Face, and whether
  the in-memory file system of a 32 GiB instance holds the download comfortably (set `HF_BUCKET`
  to keep the weights in a bucket instead).
- Throughput on the L4 at 48 to 64 concurrent schedule requests, and therefore the run time
  and cost of 50,000 users. `context-llm-check --sample` measures it.
- The current Cloud Run price per L4 second was not readable from the pricing page by the
  tooling used to write this; check it before the run and bill the run from `deploy` to
  `delete`.
- vLLM's documentation says `--api-key` protects `/v1`, `/v2`, `/inference` and `/cohere`;
  `/health` and `/metrics` stay open. The service does nothing else, and only the model's
  answers to our prompts can be obtained with the key.
