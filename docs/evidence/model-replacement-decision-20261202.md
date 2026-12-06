# Replacement decision for the synthetic-v0.3 candidate: 2026-12-02

A review of the recorded evidence against the criteria of
[docs/model-replacement.md](../model-replacement.md). No cloud job was run for this page; every
number below is copied from the linked records. Synthetic users only.

| | Candidate | Champion (serving now) |
|---|---|---|
| Model | transformer `w14`, pipeline run `20261129T221845Z` | `20261107T231608Z/w14/transformer` |
| Trained on | `synthetic-v0.3` (50,000 users, image `681a9c0-cu132`) | `synthetic-v0.2` (5,000 users) |
| Bundle | `gs://<bucket>/pipelines/runs/20261129T221845Z/promotion/` | `gs://<bucket>/pipelines/champions/20261107T231608Z-w14/` (assembled from the run folder plus `reconcile-model.json` as `serving.json`) |
| `transformer.pt` | `6ca272c5afa00b68...` | `cb1f14d6e2587234...` |
| `meta.json` | `3897026ce153d0e9...` | `cfda1d3df118e8d5...` |

## Criteria

| # | Criterion | Observed | Holds |
|---|---|---|---|
| 1 | Provenance | gate accepted: clean commit, registered version, hashes bound | yes |
| 2 | Absolute MAE and width | 12.30 min / 48.7; 938 steps / 3909; 1.169 bpm / 4.93 (validation) | yes |
| 3 | Not worse than global correction | gate accepted (overall and per group) | yes |
| 4 | MAE not worse than the champion | validation 12.30 vs 12.69, 938 vs 957, 1.169 vs 1.189; frozen v0.2 test 11.72 vs 12.17, 968 vs 987, 1.16 vs 1.18 | yes, on both sets |
| 5 | Coverage 0.88 to 0.95 | validation 0.917 / 0.900 / 0.906; v0.2 test 0.920 / 0.899 / 0.909, by cohort 0.894 to 0.933 | yes (checked by hand against the `v2` band; the recorded gate run used the `v1` band 0.80 to 0.98) |
| 6 | Attribution not below the champion on the same paired validation days | measured 2026-12-02 with `healthops-holdout` on the 7,527 validation users (same split as the gate): candidate 0.852 / 0.768 / 0.912, champion 0.835 / 0.748 / 0.912 (sleep / steps / resting HR) | yes (by hand, see the reruns below; the `v2` gate could not read the run's pre-`v2` evidence) |
| 7 | Missing-data rule | held exactly (gate) | yes |
| 8 | Sample sizes | 7,527 validation users; identical counts for candidate, baseline and champion (gate) | yes |
| 9 | Frozen test set: MAE, coverage, attribution | MAE lower in eight of nine cohort cells, tied in one; coverage inside the band; attribution (rerun 2026-12-02) candidate 0.853 / 0.784 / 0.886, champion 0.833 / 0.752 / 0.886 | yes |
| 10 | Serving compatibility | API image `api@sha256:7063f222...` built from this bundle with both hashes verified; Cloud Run revision `healthops-ms3-api-00024-rqq` serving it since 2026-12-03 00:01 UTC ([record](model-replacement-cloud-20261203.md)) | yes; the served-version probe is pending a synthetic account token |

Also recorded: coverage is lower than the champion's by 0.01 to 0.03 on every metric and set
(intervals 5 to 8 % narrower), inside the band but a consistent direction worth watching across
retrainings. The pipeline's gate step crashed on the champion folder (no `serving.json`) and
was rerun as a standalone job with the assembled bundle. The v0.3 schedules use only 11
distinct event names (the model reused the eight few-shot templates); this is not a criterion.

## Decision

Approved for replacement, by hand, on 2026-12-02. Every criterion that can be measured without
a new training run holds, including 6 and 9 after the reruns below: lower MAE than the champion
on every metric on both held-out sets, intervals 5 to 10 % narrower with coverage 0.90 to 0.92
(inside the band), attribution equal or higher on every metric on the same paired days, the
missing-data rule exact, identical sample sizes. What the record lacks is a formal `v2` gate
acceptance: the gate judges the evidence files the training job wrote, and the 2026-11-29 job
predates the attribution rule, so under `v2` it stops at "invalid or missing evidence" before
judging any number. The owners chose not to retrain for that; the serving manifest of this
candidate is the one the `v1` gate wrote on 2026-11-29. Criterion 10 is checked by the API image
build during the replacement procedure. The champion in `src/api-service/reconcile-model.json`
was replaced on 2026-12-03 ([record](model-replacement-cloud-20261203.md)).

## Reruns with the `v2` code (2026-12-02, UTC)

Image `model-training:f1ef06e-cu132` (built from the merge commit that carries `v2`), CPU
jobs in `northamerica-northeast2`, run by a team member from Cloud Shell. Outputs in the bucket.

| Job | Time | Output | Result |
|---|---|---|---|
| `validate-promotion-v2-20261129T221845Z` (`healthops-promote`, `--champion-bundle`, `--out .../promotion-v2`) | 22:37 to 22:47 | `runs/20261129T221845Z/promotion-v2/evaluation.json` (no release files) | policy `reconciliation-promotion-v2`, sha `7a6ab5ea`, `accepted: false`, reason `invalid or missing evidence (KeyError)`: the candidate's `metrics.json` has no `attribution` block |
| `holdout-v2-synthetic-v0.2-test` (`healthops-holdout --split test`, frozen 756 users) | 22:48 to 22:51 | `holdout/synthetic-v0.2-test-20261202T224809Z/` | table below |
| `holdout-v2-synthetic-v0.3-val` (`healthops-holdout --split val`, 7,527 users, split `ddbbf212`) | 22:53 to 22:58 | `holdout/synthetic-v0.3-val-20261202T225325Z/` | table below |

Frozen test users of `synthetic-v0.2` (756 users, 45,032 user-days):

| Metric | Candidate MAE | Champion MAE | Candidate coverage | Champion coverage | Candidate width | Champion width | Candidate attribution | Champion attribution |
|---|---|---|---|---|---|---|---|---|
| sleep (min) | 11.72 | 12.17 | 0.920 | 0.934 | 47.5 | 49.9 | 0.853 | 0.833 |
| steps | 968 | 987 | 0.899 | 0.911 | 4061 | 4411 | 0.784 | 0.752 |
| resting HR (bpm) | 1.16 | 1.18 | 0.909 | 0.926 | 4.93 | 5.29 | 0.886 | 0.886 |

Validation users of `synthetic-v0.3` (7,527 users, 449,903 user-days; the champion's rows equal
the gate's re-evaluation of 2026-11-29 to the last digit):

| Metric | Candidate MAE | Champion MAE | Candidate coverage | Champion coverage | Candidate width | Champion width | Candidate attribution | Champion attribution |
|---|---|---|---|---|---|---|---|---|
| sleep (min) | 12.30 | 12.69 | 0.917 | 0.930 | 48.7 | 51.1 | 0.852 | 0.835 |
| steps | 938 | 957 | 0.900 | 0.913 | 3909 | 4269 | 0.768 | 0.748 |
| resting HR (bpm) | 1.17 | 1.19 | 0.906 | 0.923 | 4.93 | 5.32 | 0.912 | 0.912 |

Normalised MAE 0.1233 vs 0.1260 (validation) and 0.1229 vs 0.1256 (frozen test); mean coverage
0.908 vs 0.922 and 0.909 vs 0.924. By cohort the candidate has lower or equal MAE in every cell
of both sets; its lowest coverage cell is 0.894 (paired resting HR, frozen test).
