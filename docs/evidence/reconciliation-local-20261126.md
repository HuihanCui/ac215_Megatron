# Local reconciliation evaluation and release boundaries

Observed on 2026-11-26. Synthetic data only; raw tables, predictions and weights remain ignored.
These are local Linux CPU experiments and kind deployments, not Vertex or cloud model releases.

## Initial full-data experiment (rejected)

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


## Clean-source full-data experiment (accepted)

A new run used training source frozen directly from committed
`4f77d1f9f63b532122b4ebeb702f38f9cbb266f8`. It repeated the complete registered dataset, split,
seed and unchanged 14-day configuration above. Fitting took 624.1 seconds and prediction
5.1 seconds; early stopping again selected 22 epochs. The gate returned `accepted: true`,
selected `w14` and no rejection reasons. All four serving-bundle files were produced.
The earlier rejected run was preserved without editing its provenance.

Validation measurements and weight SHA were identical to the earlier run in this fixed CPU
configuration; this observation does not establish reproducibility on different hardware.
The accepted model version is `reconciliation-promotion-v1-aa0ade6eaac5c5c8`; metadata SHA is
`cfda1d3df118e8d545a2f61f13cf1a24c5481b5ae406f82c15595ab1a18b79df`.
A separate incumbent re-evaluation loaded the accepted bundle and recomputed its full validation
predictions without fitting. Its gate also accepted the candidate. This reused the same dataset;
it does not establish successful retraining on newly arrived data.

## Real accepted-model release and recovery

The local artifact consumer verified the accepted bundle, and the API image build loaded it
through the actual serving validator. kind used real containerd manifest digests:

- Accepted API: `docker.io/library/healthops-ms5-api@sha256:6e4f6c6cafb25c57423d62f411809fbb02a940181ed0ec754c4a017c933f7dc0`.
- Subsequent code-only API: `docker.io/library/healthops-ms5-api@sha256:032309bca056ecd393531d37d419cb8a255b458e90d551956fe686843bb5e5d6`.
- Web: `docker.io/library/healthops-ms5-web@sha256:f6dde4832d7cb0163dd3d1deddc7fc72434ab9621f1147c5499c39712e629352`.

| Observed operation | Result |
| --- | --- |
| Accepted candidate rollout | Served expected weight SHA/version and non-null reconciliation q50; complete Step 32 Writer answer, two cards, 48.096 s question time |
| Code-only update without baked-in model | Retained the accepted init image and model; same verification, 46.941 s |
| Deliberately nonexistent Web image | Release failed; both prior images restored; schema not downgraded |
| Post-rollback question | Expected reconciliation SHA retained; complete Step 32 answer, two cards, 46.853 s |

These are three single requests, not a latency benchmark. Raw reports remain ignored under
`.local/model-release-real`. The bundle URI is an explicit local file URI; no GCS upload or
Vertex execution is implied. The reconciliation Transformer is separate from the fixed Step 32
Qwen Writer used to generate the natural-language answer.

The first rollout attempt correctly rolled back after its old port-forward died with the
replaced Web Pod. Local verification now opens a fresh ephemeral tunnel after rollout and
closes it even on failure. The first post-rollback identity handshake returned 503; a later
attempt passed without changing data or credentials. A stale upstream connection during Pod
replacement is a possible cause, not a proven trace. Verification now retries only that
read-only handshake on 503, at most four attempts with 1/2/3-second backoffs. Persistent 503,
auth denials and model errors still fail; inference requests are never automatically repeated.

Repository regression tests now cover exact local URI binding, tunnel cleanup, bounded session
retry, wrong model identity, stale champions and concurrent-operator rollback conflicts.
Cloud trigger-to-training-to-release acceptance remains pending.
