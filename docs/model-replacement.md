# Replacing the reconciliation model: criteria, procedure, evidence

This page is the single statement of when a retrained reconciliation model replaces the one the
API serves, how the decision is made and what is recorded. The decision is automatic: the
versioned policy `src/model-training/training/promotion-policy-v1.json` (revision
`reconciliation-promotion-v2`), enforced by `healthops-promote`
([contract](../src/model-training/training/PROMOTION.md)), accepts or rejects a candidate, and
the retraining workflow `.github/workflows/retrain.yml` builds and rolls out an accepted one.
The only decision a person makes is to start a retraining.

## Criteria

All comparisons are between the candidate and the incumbent ("champion", the model the
workflow snapshots from the running deployment before training) on the **same users and days**:
the gate re-evaluates the champion's immutable bundle on the candidate's validation split
(`training/champion.py`). Numbers measured on different user sets are never compared.

| # | Criterion | Where it is enforced | Threshold |
|---|---|---|---|
| 1 | Provenance: non-smoke run, registered `synthetic-*` version, manifest and split hashes, clean full commit, model configuration matches the saved weights | gate (`promotion.assess`) | exact |
| 2 | Absolute error and interval width per metric | gate | sleep MAE ≤ 60 min, width ≤ 180; steps ≤ 1500 / 6000; resting HR ≤ 10 bpm / 30 |
| 3 | Not worse than the same-run global-correction baseline | gate | overall ratio ≤ 1.0; per cohort and history band ≤ 1.05 |
| 4 | Not worse than the champion, per metric | gate (with `--champion-bundle`) | MAE ratio ≤ 1.0 |
| 5 | Calibration: empirical 90 % interval coverage per metric | gate | 0.88 ≤ coverage90 ≤ 0.95 |
| 6 | Attribution on paired validation days (the estimate moves away from the device with the larger true error) | gate (with `--champion-bundle`) | ≥ 100 paired days per metric; accuracy not below the champion's on the same days (`maximum_champion_attribution_drop` 0.0) |
| 7 | Missing-data rule: no estimate without a reading, an estimate with one | gate | exact |
| 8 | Sample sizes | gate | ≥ 100 validation user-days per metric, ≥ 20 per cohort and history band, identical counts for candidate, baseline and champion |
| 9 | Serving compatibility: the API image build loads the weights with the serving code and runs the fixed synthetic window (`healthops.reconciliation.validate`) | API image build (`INSTALL_RECONCILE=true`) | build fails otherwise |

Criteria 1 to 8 are the policy; a candidate that fails any of them is rejected by the gate (exit
code 2, no `serving.json`) and the workflow stops. Criterion 9 is the image build in the
workflow's `promote` job; a failed build stops the rollout. Thresholds are changed by editing the
policy file and bumping its `version`, never for one experiment. Revision history: `v1`
(coverage band 0.80 to 0.98, no attribution rule) accepted the November 2026 candidate; `v2`
narrows the band to the plan's 0.88 to 0.95 and adds criterion 6. Until 2026-12-03 the plan also
had a manual comparison on the test users of the previous data version; it was removed so that
the gate alone decides, and the dated evidence files below still show it for the candidate that
was replaced by hand.

Why validation users decide: the gate selects a window and compares it with the champion, so
whichever users it reads become part of model selection. The test split of every data version
stays untouched by any decision and is reported only (`evaluate.py`).

What the criteria do not establish: clinical accuracy, behaviour on real device data, or
quality of the assistant's answers. All numbers come from synthetic users.

## Procedure for one retraining

1. **Start (the one manual step).** Either run the workflow by hand on `main` (Actions,
   "Retrain and promote reconciliation", "Run workflow", optionally naming a registered
   `synthetic-v*` version; empty means the newest), or push a registration of a new data
   version (DVC pointer and manifest in `data/`) or a reconciliation code change to `main`,
   which starts it after CI succeeds (`src/ml-workflow/pipeline/trigger.py`). A version that
   is not registered is refused before anything is submitted.
2. **Train and gate (automatic).** The workflow snapshots the serving champion
   (`src/deployment/kubernetes/champion_snapshot.py`), builds the training image for the tested
   commit, and runs the Vertex AI Pipeline: prepare, train the 14- and 30-day windows, compare,
   then `healthops-promote --champion-bundle` on the validation users. The gate writes
   `runs/<run_id>/promotion/evaluation.json`; an accepted candidate also gets `serving.json`,
   `transformer.pt`, `meta.json` there. A rejection fails the pipeline step and the workflow ends.
3. **Build and roll out (automatic, `MS5_ML_DEPLOY_ENABLED`).** The `promote` job re-verifies
   the accepted bundle against the policy, commit and data version
   (`src/ml-workflow/pipeline/artifacts.py`), builds the API image with the weights inside
   (criterion 9), and runs `src/deployment/kubernetes/release.py`: it checks that the champion
   is still the one that was snapshotted, replaces the API Pod template, verifies a synthetic
   reconciliation response and rolls back on failure. The release report is kept as a workflow
   artifact.
4. **Record.** Add the run id, data version, gate verdict with policy revision and the release
   outcome to an evidence file under `docs/evidence/` and the [evidence index](evidence/README.md).
   For the Cloud Run service, which the workflow does not deploy to, update
   `src/api-service/reconcile-model.json` to the accepted bundle and rebuild with
   `src/deployment/cloud-run/cloudbuild-reconcile.yaml`, as in the
   [December 2026 record](evidence/model-replacement-cloud-20261203.md).

## Monitoring

Every retraining repeats steps 1 to 4 with the same policy revision and the same tables, so the
results stay comparable across candidates. The workflow is in the repository and tested locally
(trigger decisions, pipeline compilation, bundle verification, release controls) but disabled by
the repository variables `MS5_ML_ENABLED` and `MS5_ML_DEPLOY_ENABLED` and has not run in the
cloud; enabling it needs the training budget and the identities listed in
[workflow operations](../src/ml-workflow/README.md). The Cloud Monitoring dashboard and 5xx
alert (`src/deployment/monitoring/`) watch the API's availability, not model quality.

## Evidence

- [Retraining run on synthetic-v0.3](evidence/retrain-synthetic-v0.3-20261129.md): the gate
  (`v1`) accepted candidate `w14` with the champion re-evaluated on the same validation users.
- [Replacement decision](evidence/model-replacement-decision-20261202.md): every criterion
  measured for that candidate, attribution recovered by re-scoring the same validation users
  because the training job predates policy `v2`.
- [Replacement on Cloud Run](evidence/model-replacement-cloud-20261203.md): the served
  manifest, images and the public classroom check.
