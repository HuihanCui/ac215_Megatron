# Replacing the reconciliation model: criteria, procedure, evidence

This page is the single statement of when a retrained reconciliation model replaces the one the
API serves, how the decision is made and what has to be recorded. The automatic part of the
criteria is the versioned policy `src/model-training/training/promotion-policy-v1.json`
(revision `reconciliation-promotion-v2`), enforced by `healthops-promote`
([contract](../src/model-training/training/PROMOTION.md)). The manual part is what a person
checks and writes down before changing `src/api-service/reconcile-model.json`.

## Criteria

All comparisons are between the candidate and the incumbent ("champion", the model pinned in
`reconcile-model.json`) on the **same users and days**: the gate re-evaluates the champion's
immutable bundle on the candidate's validation split (`training/champion.py`), and
`healthops-holdout` scores both bundles on the frozen test users of the previous data version.
Numbers measured on different test sets are reported, never compared.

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
| 9 | Second held-out set: both bundles on the frozen test users of the previous version | manual, `healthops-holdout` | MAE not higher on any metric; coverage inside the band of criterion 5; attribution not lower on any metric |
| 10 | Serving compatibility: the API image build loads the weights with the serving code and runs the fixed synthetic window (`healthops.reconciliation.validate`) | API image build (`INSTALL_RECONCILE=true`, `cloudbuild-reconcile.yaml`) | build fails otherwise |

Criteria 1 to 8 are the policy; a candidate that fails any of them is rejected by the gate (exit
code 2, no `serving.json`). Criteria 9 and 10 are checked by a person and recorded. Thresholds
are changed by editing the policy file and bumping its `version`, never for one experiment.
Revision history: `v1` (coverage band 0.80 to 0.98, no attribution rule) accepted the
November 2026 candidate; `v2` narrows the band to the plan's 0.88 to 0.95 and adds criterion 6.

What the criteria do not establish: clinical accuracy, behaviour on real device data, or
quality of the assistant's answers. All numbers come from synthetic users.

## Procedure for one retraining

1. Register the data version (DVC pointer and manifest in `data/`), run the pipeline
   (`make pipeline`, 14-day window) with `--champion-bundle` pointing at the incumbent's
   immutable bundle directory containing `serving.json`. The current champion directory is
   `pipelines/champions/20261129T221845Z-w14/`. The gate writes `runs/<run_id>/promotion/evaluation.json`; an accepted
   candidate also gets `serving.json`, `transformer.pt`, `meta.json` there.
2. Re-prepare the previous data version with the current code and run `healthops-holdout
   --split test` with both bundles. The output has `evaluation.json` and `RESULTS.md`.
3. Write one evidence file under `docs/evidence/` with: run id, image commit, data version and
   hashes, the gate verdict and policy revision, the two comparison tables (validation and frozen
   test), attribution for both models on both sets, anything that deviated from the plan, and the
   decision. Add it to the [evidence index](evidence/README.md).
4. If every criterion holds: update `reconcile-model.json` (`model_version`, `data_version`,
   both SHA-256 values, `uri` of the accepted bundle), rebuild the API image with
   `src/deployment/cloud-run/cloudbuild-reconcile.yaml` (criterion 10 runs inside the build),
   deploy, call `GET /v1/tools/reconcile` once and record the response's model version. If not:
   record the failing criteria and keep the champion. Either outcome is an evidence file.
5. After a replacement, assemble the new champion bundle (`transformer.pt`, `meta.json`,
   `serving.json`) under `pipelines/champions/` so the next gate can re-evaluate it.

## Monitoring

"Monitoring" here means repeating steps 1 to 3 for every retraining and keeping the results
comparable: same policy revision, same frozen test users, same tables. It is a manual procedure
run by a team member; there is no automatic retraining in operation. The repository carries a
prepared automation (`.github/workflows/retrain.yml`: trigger on data or model changes, Vertex
pipeline, gate, guarded rollout), but it is disabled by repository variables, has never run in
the cloud, and its Kubernetes release path only accepts bundle URIs under
`pipelines/runs/ms5-*/promotion/`. Enabling it is a separate decision with its own budget and
identity approvals. The Cloud Monitoring dashboard and 5xx alert
(`src/deployment/monitoring/`) watch the API's availability, not model quality.
