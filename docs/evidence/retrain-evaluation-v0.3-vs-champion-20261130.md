# Candidate (synthetic-v0.3) versus champion (synthetic-v0.2): two held-out sets

Observed 2026-11-29/30 (UTC). Candidate: transformer `w14` of pipeline run `20261129T221845Z`,
release bundle `pipelines/runs/20261129T221845Z/promotion/` (`transformer.pt`
`6ca272c5afa00b68...`). Champion: `20261107T231608Z/w14/transformer`, the model in
`src/api-service/reconcile-model.json`, bundled at `pipelines/champions/20261107T231608Z-w14/`.
Both scored by the same code (`healthops-promote` gate and `healthops-holdout`) on the same
users and days; hashes verified before loading. Synthetic data only.

## 1. Validation users of synthetic-v0.3 (7,527 users; gate `promotion/evaluation.json`)

| Metric | Candidate MAE | Champion MAE | Candidate coverage | Champion coverage | Candidate width | Champion width |
|---|---|---|---|---|---|---|
| sleep (min) | 12.30 | 12.69 | 0.917 | 0.930 | 48.7 | 51.1 |
| steps | 938 | 957 | 0.900 | 0.913 | 3909 | 4269 |
| resting HR (bpm) | 1.169 | 1.189 | 0.906 | 0.923 | 4.93 | 5.32 |

Gate `reconciliation-promotion-v1`: accepted. Full tables in
[retrain-synthetic-v0.3-20261129.md](retrain-synthetic-v0.3-20261129.md).

## 2. Frozen test users of synthetic-v0.2 (756 users, 45,032 user-days; `healthops-holdout`)

`synthetic-v0.2` was re-prepared with the current code (`holdout-prepare-synthetic-v0.2`,
31 s, splits 3,494 / 750 / 756, split hash `f8a924414946`, identical users to the November 7
run because the split is a hash of the user id). Output:
`gs://<bucket>/pipelines/holdout/synthetic-v0.2-test-20261129T221845Z/{RESULTS.md,evaluation.json}`.

| Metric | Candidate MAE | Champion MAE | Candidate coverage | Champion coverage | Candidate width | Champion width |
|---|---|---|---|---|---|---|
| sleep (min) | 11.72 | 12.17 | 0.920 | 0.934 | 47.5 | 49.9 |
| steps | 968 | 987 | 0.899 | 0.911 | 4061 | 4411 |
| resting HR (bpm) | 1.16 | 1.18 | 0.909 | 0.926 | 4.93 | 5.29 |

By cohort the candidate has lower MAE in eight of nine cells and ties the ninth (Fitbit-only
resting HR, 1.39 both); the largest gains are for paired users (sleep 10.28 vs 11.36 min, steps
565 vs 630). Coverage is lower by 0.01 to 0.03 everywhere, lowest cell 0.894 (paired resting
HR), all inside the policy band. Normalised MAE 0.1229 vs 0.1256; mean coverage 0.909 vs 0.924.

## 3. Attribution

The holdout command scores error and calibration only. Attribution comes from each model's
own test report: candidate on the v0.3 test users 0.86 / 0.77 / 0.91 (sleep / steps / resting
HR, `w14/RESULTS.md`); champion on the v0.2 test users 0.75 for steps
([pipeline-window-comparison.md](pipeline-window-comparison.md)). Measured on different test
sets; the steps attribution is not lower.

## Against the plan's replacement criteria

| Criterion | Result |
|---|---|
| MAE not worse than the champion | better on all three metrics on both held-out sets |
| Coverage within 0.88 to 0.95 | 0.90 to 0.92 overall, 0.894 to 0.933 by cohort |
| Attribution not lower | 0.77 vs 0.75 on steps, on different test sets |
| Promotion policy | accepted by `reconciliation-promotion-v1` with the champion re-evaluated |

The replacement itself (updating `reconcile-model.json` to the candidate's hashes and URI and
rebuilding the API image) is the next step and was not done here.
