# Retraining on synthetic-v0.3: Vertex AI Pipeline run 20261129T221845Z

Observed on 2026-11-29 (UTC) in Cloud Shell by a team member; recorded from the console, the
job logs, `w14/RESULTS.md` and `promotion/evaluation.json` in the bucket. Synthetic data only.

## Run

| | |
|---|---|
| Pipeline | `healthops-reconciliation-training`, `src/ml-workflow`, submitted with `make pipeline` |
| Region | `northamerica-northeast2` (an L4 was unavailable in us-east4 at 19:48: "Resources are insufficient in region") |
| Image | `model-training:681a9c0-cu132` (commit `681a9c0`, clean) |
| Data | `synthetic-v0.3`, manifest `17b29c9c...`, all 50,000 users, split by user-id hash 35,096 / 7,527 / 7,377 (`ddbbf212...`) |
| Window | 14 days; machine `g2-standard-8` + 1 NVIDIA L4; prepare on `n1-highmem-16` |
| Steps | prepare 8 min (22:18:52 to 22:26:34), train 41 min (to 23:07:34), compare 2 min, gate crashed (see below) and was rerun alone: 6 min, accepted |
| Tracking | W&B project `healthops-m3`, group `pipeline-synthetic-v0.3-20261129T221845Z` |
| Outputs | `gs://ac215-project-509705-healthops-data/pipelines/runs/20261129T221845Z/{prepared,w14,comparison,promotion}/` |

Smoke runs the same day: `20261129T192324Z` (us-east4; prepare 24 min for 200 users, train
failed on the L4 stockout), `20261129T201658Z` (Toronto; prepare cancelled at the 60 min step
limit) and, after the fix below, `20261129T215432Z` (Toronto; prepare 5 min, train 4.5 min,
compare 3.5 min, gate rejected the smoke candidate by design).

## Fix made during the run

Reading a version through the `/gcs` mount was the bottleneck: parquet readers seek, and every
seek is a request to the bucket (24 min in-region, over 70 min cross-region, for 200 users).
`training/data.py` now copies the five files of a version to the job's local disk in one pass
before reading them (commit `681a9c0`); prepare for all 50,000 users then took 8 minutes.

The pipeline's gate step crashed with `FileNotFoundError: .../serving.json` because the
champion folder of 2026-11-07 (`runs/20261107T231608Z/w14/models/transformer/`) predates the
bundle format. An immutable champion bundle was assembled in the bucket
(`pipelines/champions/20261107T231608Z-w14/`: `transformer.pt`, `meta.json` and
`src/api-service/reconcile-model.json` as `serving.json`; the gate verifies the two hashes), and
`healthops-promote` was rerun as a standalone custom job on the same image with
`--run-root`, `--prepared` and that `--champion-bundle`. The pipeline should take a bundle
folder in that format from now on.

## Held-out test users of synthetic-v0.3 (7,377 users; `w14/RESULTS.md`)

| Model | Sleep MAE (min) | Steps MAE | Resting HR MAE (bpm) | Coverage 90 % (sleep / steps / HR) | Width 90 % | Attribution (sleep / steps / HR) |
|---|---|---|---|---|---|---|
| transformer w14 (new) | 12.29 | 932 | 1.16 | 0.92 / 0.90 / 0.91 | 48.8 / 3870 / 4.9 | 0.86 / 0.77 / 0.91 |
| global correction | 13.34 | 1195 | 1.22 | | | 0.85 / 0.49 / 0.91 |
| device average | 18.32 | 1178 | 1.78 | | | 0.44 / 0.45 / 0.59 |
| Apple only | 20.14 | 1487 | 1.40 | | | 0.43 / 0.38 / 0.68 |
| Fitbit only | 17.32 | 969 | 2.24 | | | 0.57 / 0.62 / 0.32 |

## Champion versus candidate on the same validation users (7,527; `promotion/evaluation.json`)

The champion (`20261107T231608Z/w14/transformer`, trained on `synthetic-v0.2`) was re-evaluated
on the candidate's validation split, so both numbers come from the same users and days.

| Metric | Candidate MAE | Champion MAE | Candidate coverage | Champion coverage | Candidate width | Champion width |
|---|---|---|---|---|---|---|
| sleep (min) | 12.30 | 12.69 | 0.917 | 0.930 | 48.7 | 51.1 |
| steps | 938 | 957 | 0.900 | 0.913 | 3909 | 4269 |
| resting HR (bpm) | 1.169 | 1.189 | 0.906 | 0.923 | 4.93 | 5.32 |

Normalised MAE 0.1233 (candidate) vs 0.1260 (champion); overall coverage 0.908 vs 0.922. By
cohort the candidate is better on every metric for paired and Apple-only users and on steps and
resting HR for Fitbit-only users (sleep 14.04 vs 14.19); by history length all three bands are
within 0.6 min, 40 steps and 0.01 bpm of each other. The estimate rule (no estimate without a
reading, an estimate with one) held exactly.

Gate verdict (`reconciliation-promotion-v1`, policy sha `0cc9b486...`): **accepted**, selected
`w14`, no reasons. Candidate hashes: `transformer.pt` `6ca272c5afa00b68...`, `meta.json`
`3897026ce153d0e9...`.

## Not done here

The plan's second held-out comparison, both models on the frozen 756 test users of
`synthetic-v0.2`, and the replacement of the champion (`reconcile-model.json`, API image) are
later steps and were not started.
