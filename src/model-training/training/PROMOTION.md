# Reconciliation promotion gate

`healthops-promote --run-root <run-root> --out <new-release-directory>` evaluates the
`w<number>` runs produced by the reconciliation workflow. It does not retrain the Step 32
Writer, update a database, publish an image or modify a running API.

The versioned policy is `promotion-policy-v1.json` (the file name identifies the policy; its
`version` field identifies the revision, currently `reconciliation-promotion-v2`). Its
thresholds must be reviewed as policy changes, not relaxed to make a particular experiment
pass. It requires
non-smoke synthetic provenance, full clean Git commit identity, manifest/split hashes,
completed training, matching model configuration, finite validation metrics, at least 100
validation user-days per metric and 20 per cohort/history group. A missing value rejects.

| Metric | Unit | Maximum MAE | Maximum 90% interval width |
| --- | --- | ---: | ---: |
| Sleep | minutes | 60 | 180 |
| Steps | steps | 1500 | 6000 |
| Resting heart rate | bpm | 10 | 30 |

All metrics must have empirical 90% interval coverage between 0.88 and 0.95. Overall MAE may
not exceed the same-run global-correction baseline; cohort/history MAE allows at most 5%
regression. All observed readings require predictions, while days with no readings must have
no estimate. Empty groups or absent missing-day evidence cannot silently satisfy the rule.
Paired attribution (`evaluate.attribution`: on validation days with both readings, does the
estimate move away from the device with the larger true error) must be reported with at least
100 paired days per metric; with a champion it may not fall below the champion's accuracy on
the same days (`maximum_champion_attribution_drop`, 0.0). These are validation requirements,
not claims of clinical accuracy.

Revision `v1` (coverage 0.80 to 0.98, no attribution rule) was the policy for the first cloud
gate run on `synthetic-v0.3`; `v2` adopts the replacement criteria of
[docs/model-replacement.md](../../../docs/model-replacement.md). A report carries the policy
hash, so an `evaluation.json` written under `v1` cannot be mistaken for a `v2` verdict.

Training now records validation scores for the rule baselines as well as the learned model.
Only validation users select a window and decide replacement; test-set scores remain
reporting-only and no other comparison takes part in the decision. Accepted
windows must share data version, manifest, split and code identity. The lowest normalized
validation MAE wins, with the window label as a deterministic tie-breaker.

For an existing deployment, `--champion <serving.json>` also rejects overall per-metric
MAE regression and attribution regression against the champion, but only if it was evaluated
on the **same validation split and dataset**. A stale champion manifest is rejected; the command does not pretend
that metrics from a different dataset are comparable. Use `--champion-bundle` with `--prepared` for automatic re-evaluation as described below.
Cloud deployment of an accepted bundle remains unverified.

An accepted directory contains `transformer.pt`, `meta.json`, `serving.json` and
`evaluation.json`. File hashes are checked again before copying, and `evaluation.json` is
written last. Existing output directories are refused. Object-backed storage can expose
partial writes; release consumers must require an accepted completion report, validate all
hashes and load the weights with the API's `TransformerPredictor` before rollout. The report
binds the policy hash, metrics/run hashes and synthetic training provenance. It is not a
signature against a malicious artifact producer; the trusted training/release identity is
part of the deployment boundary.

Rejected directories contain an evaluation report and no serving manifest or weights. Exit
code 2 makes the Vertex gate step fail, preventing a rejected candidate from advancing.
The CLI does not delete failed output directories or overwrite previous releases.

Tests distinguish illustrative metric fixtures from actual training: `test_promotion.py`
checks acceptance/rejection, provenance, calibration, cohort regression, champion MAE and
attribution regression, missing attribution evidence and artifact changes with controlled
fixtures. `test_training.py` prepares a synthetic cohort,
trains two small Transformer windows, compares them and observes rejection of both smoke
models. Neither test constitutes evidence that a production candidate passes the policy.

## Re-evaluate the incumbent on new data

Pass `healthops-promote --champion-bundle /path/to/immutable/bundle --prepared /path/to/prepared`
when an active champion exists. `champion.re_evaluate` verifies weight/meta hashes, loads the
existing architecture without fitting, checks the prepared split hash and predicts only
validation users. The resulting comparison binds the old weights to the new data version
and split; historical validation scores are never silently reused for a new dataset.
The completion report contains this aggregate champion evaluation.

A training test fits a tiny model, verifies exact save/load prediction parity, checks that
only validation users reach prediction, compares recalculated scores and rejects altered
metadata. This is a real local model-path test, not evidence that a full candidate passes
the policy.

## Candidate API compatibility

After the workflow consumer verifies provenance and copies the immutable bundle into the
ignored `src/api-service/models/reconcile/` build directory, build with both
`INSTALL_RECONCILE=true` and `RECONCILE_MODEL_DIR=/app/models/reconcile`. The Docker build
runs `python -m healthops.reconciliation.validate` against those bytes. It loads the serving
architecture and exercises a fixed synthetic window for all three metrics. Bad architecture
or nonphysical output fails the build even when an artifact's hashes match. The selected
model directory becomes part of the image configuration. Kubernetes retains the candidate
image as an init container and mounts its copied weights read-only; rollback restores both
the API image and model template. This does not replace validation-quality or HTTP checks.

The retraining workflow (`.github/workflows/retrain.yml`) connects incumbent snapshot, training,
this gate, verified download, image build and guarded rollout, so that once a person starts a
retraining the gate's verdict alone decides whether the candidate replaces the champion. See
[workflow operations](../../ml-workflow/README.md) and
[docs/model-replacement.md](../../../docs/model-replacement.md). Local control tests do not
establish cloud execution; the workflow is disabled until the separate training budget and
identities are approved.
