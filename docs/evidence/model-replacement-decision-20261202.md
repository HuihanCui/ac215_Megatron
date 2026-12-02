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
| 6 | Attribution not below the champion on the same paired validation days | candidate 0.86 / 0.77 / 0.91 on the v0.3 **test** users; champion 0.75 for steps on the v0.2 **test** users; nothing measured on the same days | **unverified** |
| 7 | Missing-data rule | held exactly (gate) | yes |
| 8 | Sample sizes | 7,527 validation users; identical counts for candidate, baseline and champion (gate) | yes |
| 9 | Frozen test set: MAE, coverage, attribution | MAE lower in eight of nine cohort cells, tied in one; coverage inside the band; attribution not computed by the holdout command at the time | MAE and coverage yes; attribution **unverified** |
| 10 | Serving compatibility | no API image built from this bundle yet | **not done** |

Also recorded: coverage is lower than the champion's by 0.01 to 0.03 on every metric and set
(intervals 5 to 8 % narrower), inside the band but a consistent direction worth watching across
retrainings. The pipeline's gate step crashed on the champion folder (no `serving.json`) and
was rerun as a standalone job with the assembled bundle. The v0.3 schedules use only 11
distinct event names (the model reused the eight few-shot templates); this is not a criterion.

## Decision

The candidate meets every criterion that has been measured, under policy revision `v1` as run
and, by hand, under the MAE and coverage rules of `v2`. Criterion 6 and the attribution part of
criterion 9 have not been measured on the same users, so the candidate is **not yet approved
for replacement**. The champion in `src/api-service/reconcile-model.json` is unchanged.

To close the gap with the current code (attribution is now part of `evaluate.score`, the gate
and `healthops-holdout`):

1. Rerun `healthops-promote --run-root .../runs/20261129T221845Z --prepared .../prepared
   --champion-bundle .../champions/20261107T231608Z-w14 --out <new directory>` on the same
   image tag built from this commit. The verdict must be `accepted` under
   `reconciliation-promotion-v2` (policy sha `7a6ab5ea...`).
2. Rerun `healthops-holdout` on the re-prepared `synthetic-v0.2` test users with both bundles;
   the table now has an attribution column.
3. Append both results to this page. If criterion 6 and the attribution part of 9 hold, proceed
   with the replacement steps of the procedure (criterion 10 is checked inside the API image
   build); otherwise record the failing numbers and keep the champion.
