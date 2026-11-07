# Vertex AI Pipeline run: Transformer context window, 14 vs 30 days

Observed 2026-11-07. One run of the ML workflow in [src/ml-workflow](../../src/ml-workflow/README.md)
on Vertex AI Pipelines, region `northamerica-northeast2` (Toronto), project `ac215-project-509705`.
All data is synthetic (`synthetic-v0.2`); ground truth is the synthesizer's own.

| | |
|---|---|
| Pipeline run | `healthops-reconciliation-training-20261107t203952z` (run id `20261107T203952Z`) |
| Image | `us-east4-docker.pkg.dev/ac215-project-509705/healthops/model-training:ac38f58-cu132` (CUDA build: torch 2.15.0+cu132) |
| Steps | prepare (`n1-standard-8`) → train w14 → train w30 (each on `g2-standard-4` + 1 × NVIDIA L4, one at a time) → compare (`n1-standard-8`) |
| GPU use | **Not achieved in this run.** The jobs ran on L4 machines with the CUDA image, but W&B's system metrics recorded no GPU and the fit times match CPU training: the image lacked the library path for the driver Vertex mounts at `/usr/local/nvidia`, so PyTorch fell back to the machines' CPUs. Fixed in the Dockerfile afterwards (`LD_LIBRARY_PATH`); see the follow-up run below once recorded. The comparison itself is unaffected: the device does not change what the models learn. |
| Outputs | `gs://ac215-project-509705-healthops-data/pipelines/runs/20261107T203952Z/{prepared,w14,w30,comparison}/` |
| W&B | project `healthops-m3`, group `pipeline-synthetic-v0.2-20261107T203952Z`: runs `transformer-w14-synthetic-v0.2`, `transformer-w30-synthetic-v0.2`, `compare-transformer-w14-w30-synthetic-v0.2` |
| Durations | prepare 7.6 min; train w14 25.2 min (fit 1,427.6 s, 24 epochs, early stopping); train w30 47.0 min (fit 2,744.9 s, 23 epochs); compare 13 s |

Both models were trained from the same prepared table (209,733 training windows, 5,000 users split
70/15/15 by user-ID hash, 756 test users) with the same configuration, `d_model=64, layers=2,
epochs=30, stride=1`, differing only in `window`. The 14-day model reproduces the Transformer of
[model-training-results.md](model-training-results.md) within noise (sleep 12.3 vs 12.2 min, steps
994 vs 998, resting HR 1.17 vs 1.17 bpm).

Earlier runs the same day: a CPU smoke run (`20261107T195526Z`, `us-east4`, `n1-highcpu-16`, 200
users, tiny settings) and a GPU smoke run (`20261107T200632Z`, Toronto) proved the three stages
before the full run; their numbers are not results. Smoke runs submitted to `us-east4` and
`us-central1` stayed pending for an L4 and were cancelled.

## Results (held-out test users)

### Overall

| Window | Sleep MAE (min) | Steps MAE | Resting HR MAE (bpm) | Coverage of the 90 % interval | Steps attribution |
|---|---|---|---|---|---|
| Best rule baseline | 13.00 | 1,209 | 1.21 | n/a | 0.53 |
| **14 days** | 12.32 | 994 | 1.17 | 0.92 / 0.91 / 0.92 | 0.75 |
| **30 days** | 12.24 | 996 | 1.18 | 0.93 / 0.91 / 0.89 | 0.76 |

### Paired users (both devices), where a longer window could help

| Window | Sleep MAE | Steps MAE | Resting HR MAE | Resting HR coverage |
|---|---|---|---|---|
| 14 days | 11.56 | 630 | 1.01 | 0.91 |
| 30 days | 11.32 | 624 | 1.03 | **0.85** |

### Users with fewer than 7 days of history

| Window | Sleep MAE | Steps MAE | Resting HR MAE |
|---|---|---|---|
| 14 days | 12.13 | 1,024 | 1.17 |
| 30 days | 12.11 | 1,017 | 1.18 |

The full tables (by cohort, by history length, every baseline) are the pipeline's
`comparison/COMPARISON.md`, copied here as
[pipeline-20261107T203952Z-COMPARISON.md](pipeline-20261107T203952Z-COMPARISON.md).

## Decision: keep the 14-day window

The rule set before the run: adopt the longer window only if paired users improve by more than
about 3 % without short-history users getting worse.

- Overall, the two windows are equal within 1 %.
- Paired users gain 1 to 2 % on sleep and steps and lose 2 % on resting heart rate: below the
  threshold, and mixed.
- Short-history users are neither helped nor hurt.
- The 30-day model's intervals are less even: 0.93 to 0.95 coverage on sleep with wider intervals,
  but 0.85 on paired resting heart rate, under the 90 % promise.
- Training cost doubles (2,745 s against 1,428 s), and a 30-day model needs a month of data before
  a window is full, against two weeks.

Why more context does not help here: the error that remains after the models is the per-user device
offset. For a single-device user it is not identifiable from any length of history (a user who truly
sleeps 20 minutes less and a device that under-reads by 20 minutes produce identical data). For
paired users it is identifiable from the gap between the two devices, and 14 days of that gap already
pin it down; 16 more days add little. The flat error across history-length buckets in both windows
says the same.

## Evidence of the running system

- Vertex AI Pipelines run page (graph with the four steps, each linking to its custom job and logs):
  `https://console.cloud.google.com/vertex-ai/locations/northamerica-northeast2/pipelines/runs/healthops-reconciliation-training-20261107t203952z?project=ac215-project-509705`
- W&B runs: links in the comparison file. For this run the System tab shows no GPU (see "GPU use" above).
- Screenshots: [docs/screenshots](../screenshots/README.md) (`vertex-pipeline-run.png`,
  `vertex-training-job-gpu.png`, `wandb-training-run.png`, `wandb-run-group.png`).
- Logs: Cloud Logging under each custom job (`gcloud ai custom-jobs stream-logs <job>`), see the
  monitoring section of the ml-workflow README.

## Limits

- One run per window, one seed. Differences of 1 to 2 % are within what a different seed can move.
- Synthetic ground truth from literature priors: the comparison is about which window recovers the
  synthesizer's structure, not about real-device accuracy.
- Fit time includes window building on the CPU. In this run the GPU was not used at all (above);
  later images log the torch device at the start of every job, and W&B's System tab records GPU
  utilisation when the driver is reachable.
- The W&B key is passed to the jobs as an environment variable readable by project editors; reading
  it inside the container would be stricter.
