# Local reconciliation evaluation and release boundaries

Observed on 2026-11-26. Synthetic data only; raw tables, predictions and weights remain ignored.
This is a local Linux CPU experiment, not a Vertex job or a deployed model.

## Full-data experiment

Registered dataset `synthetic-v0.2`: 5,000 users and 298,986 user-days, split by user into
3,494 training, 750 validation and 756 test users. The five input files were downloaded from
the registered synthetic prefix and checked against the versioned manifest. No personal
records or personal database were read.

The Linux container had two CPU cores, a 3 GiB memory limit and one OpenMP thread. The
14-day Transformer used the unchanged default architecture/configuration (64 model dimensions,
two layers, batch size 256, at most 30 epochs, patience five); it stopped after 22 epochs.
Preparation took 6 seconds, fitting 624.7 seconds and prediction 5.3 seconds. W&B was disabled.
Source was frozen in a local read-only snapshot before execution.

Validation-only measurements used by the gate:

| Metric | Observed validation days | MAE | 90% interval coverage | Mean interval width |
| --- | ---: | ---: | ---: | ---: |
| sleep | 34,165 | 12.2861 | 0.9043 | 48.6127 |
| steps | 41,828 | 955.1249 | 0.8975 | 3996.7666 |
| rhr | 39,516 | 1.2280 | 0.9045 | 5.1347 |

Units are minutes for sleep, counts for steps and bpm for resting heart rate. Cohort/history
checks, missing-day behavior, absolute bounds and comparison with the same-run baseline
produced no numerical rejection reasons. Test-user results were reported separately and were
not used to choose a model or change thresholds. This run evaluated one 14-day window;
it does not establish a fresh full-data 14-vs-30-day comparison.

The gate nevertheless **rejected** the model, with exactly `invalid git_commit`. Provenance
was explicitly `a3727eaea668691d691c4c99ef125073efd32751-dirty`: source changes have not been committed. Only
`evaluation.json` was written; no accepted serving bundle was produced and no deployment ran.
No provenance field or policy threshold was changed to turn this rejection into acceptance.

- Dataset manifest SHA-256: `cc978e05f87adedd7079b08edc0d43996caf5f293fcf6b7cf09735da3f0c1514`.
- User split SHA-256: `f8a924414946440d7973bd88d2be66d447db3a820673dd67da0f75c7c2102e63`.
- Trained weight SHA-256: `aa0ade6eaac5c5c8f03a235268442afa66f38e90a630782517727e6c655c5fef`.
- Policy SHA-256: `0cc9b4864cc96fa2c1470d9858ef6d1b88a708b319415673fd557e3d3d0af5a5`.

Earlier non-smoke runs on 120 and 1,000 users were also rejected, including numerical
regressions against the baseline. More data improved this observed candidate; these sequential
experiments do not prove a general scaling law or clinical accuracy. The versioned policy
remained unchanged throughout.

## Release verification

The new release controls are implemented and tested locally with explicitly synthetic fixtures.
Tests verify that a stale incumbent is rejected before migration, tampered bytes fail download
verification, the expected reconciliation artifact and a complete Writer answer are both
required after rollout, and failed verification restores the previous model template/images.
Code-only updates retain the pinned model init image. An atomic Kubernetes JSON Patch compares
the previous Pod template before replacement to avoid overwriting a concurrent change.

A fixture API image loaded its generated weights through the real serving architecture and
checked all three metrics. Fixture acceptance metadata is test setup, not model-quality evidence.
The disabled workflow still needs a reviewed clean source revision, approved training identities
and budget, and an observed successful trigger-to-cloud-deployment run. Existing cloud evidence
predates these model-specific release changes and does not verify them.

The local kind cluster was stopped temporarily to fit the full training run within Docker's
memory allowance, then restarted with its separate loopback frontend on port 3001. The original
Compose demonstration on port 3000 was retained.

## Observed Kubernetes model mount

A separate `model-mount-fixture` Pod in local kind used the generated init-container specification
with an explicitly fixture-only local image. The init container copied the four fixed files into
an emptyDir volume; the non-root API container mounted that volume read-only and executed the
real runtime validator. The Pod reached Succeeded, and the validator returned all three metrics,
14 window days and artifact SHA `33859221d9a7c084a451114c008bccbd110111026824ef9179edb8f969a4e1f5`.
No Deployment, account, database or accepted-model pointer was changed. The fixture's evaluation
file explicitly says `accepted: false`; this test exercises mounting/loading, not the promotion
gate or quality acceptance. The terminal Pod was removed after recording its result.
