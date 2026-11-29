# Cloud data pipeline run: raw-v2, canonical-v0.2, synthetic-v0.3 (2026-11-28/29)

First run of `src/deployment/data-pipeline/run.sh` (four Vertex AI custom jobs on the team
bucket) and of the context LLM service (`src/deployment/context-llm/`), observed in Cloud
Shell by a team member and recorded here. All data is synthetic or public; nothing personal
was involved. Numbers below are what the console, the logs and the manifests showed.

## What was built

| Version | Created (UTC) | Files | Size | DVC pointer |
|---|---|---|---|---|
| `raw-v2` | 2026-11-28 22:50 | 515 | 1495 MB | `data/raw/raw-v2.dvc` |
| `canonical-v0.2` | 2026-11-28 23:15 | 3 | 49 MB | `data/processed/canonical/canonical-v0.2.dvc` |
| `synthetic-v0.3` | 2026-11-29 16:31 | 10 | 6219 MB | `data/synthetic/synthetic-v0.3.dvc` |

All three from Git commit `7c90039`, configs synced to `gs://<bucket>/configs/7c90039/`.
`synthetic-v0.3`: 50,000 users (20,000 Apple Watch only, 20,000 Fitbit only, 10,000 paired),
2,995,244 user-days, 0 users excluded, one LLM schedule per user, 481,571 events,
172 million Apple Watch heart-rate samples. Checks: [synthetic-v0.3-checks.md](synthetic-v0.3-checks.md).

## Job times (Vertex AI custom jobs, region us-east4)

| Stage | Machine | Submitted | Ended | Duration | Notes |
|---|---|---|---|---|---|
| synthea | n1-highmem-8, 200 GB | 21:20:58 | 22:37:29 | 76 min | first provisioning 6 min; 50,000 patients, 32 GB heap |
| collect | n1-standard-4 | 22:46:42 | 22:51:13 | 5 min | 2 NetHealth + 508 BIDSleep files verified |
| process | n1-highmem-4 | 23:11:35 | 23:15:45 | 4 min | |
| synthesize | n1-highmem-8 | 23:37:58 | 16:33:22 (+1 d) | 16 h 55 min | 64 requests in flight; first answers 45 s after start |

Writing parquet and CSV files to the `/gcs` bucket mount worked without any change to the
containers; the `llm_cache.jsonl` stream stayed open for the whole run as designed.

## Context LLM: what was planned and what happened

Planned: vLLM with `Qwen/Qwen3-4B-Instruct-2507` on a Cloud Run L4 (`deploy.sh`). Observed:

1. Every `gcloud run deploy` in the project failed with a bare HTTP 503 after 10 s, in
   us-central1 and us-east4, also for Google's hello image without a GPU. The audit log said
   "Deadline expired before operation could complete"; the v2 API said
   `iam.serviceaccounts.actAs` denied on `799925593771-compute@developer.gserviceaccount.com`,
   which does not exist: the project's default compute service account has been deleted.
   Fix: the service runs as its own account (`deploy.sh account`, commit `bdac941`).
2. With that, the deploy was refused: "You do not have quota for using GPUs without zonal
   redundancy"; the automatic grant of 3 L4 on first use did not happen for this project.
3. The team wanted the Toronto region, which Cloud Run GPUs do not serve. Compute Engine has
   L4 quota there, so the same container runs on a `g2-standard-4` VM
   (`vm.sh`, commit `221a033`): Docker installed by the startup script, model Ready 10 min
   after `create` (observed twice: 20:24 -> 20:33, 23:14 -> 23:24).

Throughput, measured with `uv run context-llm-check` through the real client and prompts:

| Setting | Sample | Wall time | Estimate for 50,000 users |
|---|---|---|---|
| one schema per user, 48 in flight (as first committed) | 96 | 134.1 s | 19.4 h |
| one schema for every user, 64 in flight (`25c7f7d`) | 128 | 133.0 s | 14.4 h |
| no schema (plain JSON mode), 64 in flight | 128 | 145.9 s | 15.8 h |

One schedule alone took 35 to 37 s. Structured output is therefore not the limit; the L4
produces roughly 600 to 800 output tokens per second for these prompts at this batch size,
about a third of the figure the plan assumed. All 352 sample schedules and all 50,000 run
schedules were valid on the first attempt (0 failures, 0 exclusions). The run was accepted at
this rate; the VM was recreated with a 36 h stop before the synthesize job (the first one had
a 12 h guard).

## Findings from the checks

- Schedule diversity: events per user 5 to 15 (median 10), mean duration 2.4 days, 39 % of
  user-days inside an event. But the model reused the eight few-shot template names for all
  but four of the 481,571 events (11 distinct names). The prompt says "you may reuse these
  template names"; a later version should ask for the person's own event names. The
  context values behind the names do vary (stress high on 17.5 % of days, illness 6.9 %,
  travel 4.8 %), so the trajectories are not template copies.
- Missingness per user matches `synthetic-v0.2` for every mechanism and both providers
  (for example overnight_not_worn 13.87 vs 13.69 events per Fitbit user).
- Device bias means match `v0.2` to the first decimal; the residual check (Fitbit resting
  heart rate: observation minus latent minus recorded bias) over 1,557,117 days has mean
  0.0006 bpm and SD 0.9993 bpm, the configured noise.

## Costs (list prices, to be checked against Billing)

| Item | Hours | Approximate cost |
|---|---|---|
| g2-standard-4 VM in Toronto (two instances, incl. idle time) | about 21 h | 19 USD |
| Vertex jobs (n1-highmem-8 about 18 h, others under 1 h) | about 19 h | 9 USD |
| e2-standard-8 helper VM for fetch, DVC and report | about 1 h | 0.3 USD |
| Cloud Builds, bucket storage of 7.8 GB plus the DVC copy | | cents per month |

## Versioning

`run.sh fetch` and `make dvc-track` ran on a temporary e2-standard-8 VM in us-east4 (Cloud
Shell's 5 GB disk is too small): three versions tracked, `dvc status -c` reported "Everything
is up to date", pointers and manifests committed as `1ff68f3`. The helper VM was deleted
afterwards; the GPU VM was deleted before the fetch.

## Script fixes made during the run

`deploy.sh`: own service account, `GPU_ZONAL_REDUNDANCY` switch, clean region check.
`vm.sh`: new. `run.sh`: LLM URL lookup falls through to the VM; `fetch` had a doubled `data/`
prefix. `check_endpoint.py` and `report.py`: find `configs/` outside a container.
`context.py`: one output schema for all users. Per-request `httpx` log lines (50,000 of them in
the synthesize log) are silenced from this commit on.
