# Milestone 5 requirement crosswalk

Status on December 11, 2026, against the
[official Milestone 5 requirements](https://harvard-iacs.github.io/2026-AC215/milestone5/).
Implemented, observed and submitted are separate states; each row names the observation it
relies on. All runtime evidence uses synthetic data. The
[submission checklist](submission-checklist.md) tracks what the owner still has to do.

## Current release

`main` is at `a9b7775` ("Merge milestone5 into main"), with the same tree as `milestone5` at
`373f210`. [CI 48903551661](https://github.com/HuihanCui/ac215_Megatron/actions/runs/48903551661)
passed all 18 jobs for it. Continuous delivery ([`cd.yml`](../../.github/workflows/cd.yml),
"Deploy synthetic showcase") then ran
[48903882628](https://github.com/HuihanCui/ac215_Megatron/actions/runs/48903882628), which passed on
its first attempt:

- `images` built the API and web images. The API image bundles the checksum-pinned
  reconciliation model that the gate evaluates.
- `eval-gate` passed: 127/133 live cases (95.5%) against the 94.7% baseline, 0 regressed and
  1 fixed (McNemar p = 1.000), p95 3.70 s against a 6.68 s limit
  ([release gate](../evaluation.md#release-gate)).
- `deploy` reported a release with no rollback.

The public showcase is that GKE deployment at <https://8-232-168-238.sslip.io> (cluster
`healthops-ms5-cd`, us-central1-a). The README link and the
[QR code](../screenshots/web-demo/showcase-qr.png) point at it. On December 11 a
device-comparison question on the showcase returned a "Cross-device model estimate" evidence
card. The first release from `main`, on December 6, and the checks made after it are recorded in
the [first CD release](../evidence/cd-first-release-20261206.md).

## Requirements

| Official requirement | Observed status / evidence | Remaining |
| --- | --- | --- |
| Kubernetes application | Public GKE showcase above. An earlier GKE run verified migrations, a persistent database volume, Vertex AI access through Workload Identity and isolation between browser visitors ([record](../evidence/gke-vertex-20261202.md)) | Live presentation on December 14 |
| Manual replica scaling | `kubectl scale` to 3, 1 and 2 ready API replicas on GKE; the HPA raised the API from 2 to 4 Pods under CPU load ([record](../evidence/gke-vertex-20261202.md)). An earlier GKE run scaled 2 -> 3 -> 1 -> 2 with retained identity and volume ([record](../evidence/kubernetes-gcp-20261126.md)) | Show in the final video |
| Unit tests per container; integration tests on the exposed API | CI 48903551661 for `a9b7775`: per-service suites, API tests against PostgreSQL and browser journeys against an isolated synthetic database ([testing guide](../testing.md)) | None |
| API/backend line coverage >=70%; describe gaps | Every backend service enforces 70% in CI. The [inventory](../evidence/ms5-coverage-20261210.md) from CI 48611313946 (`8232779`) lists 80.05% to 99.62% per service and the functions with uncovered lines | The function list predates the router change in `373f210`; main CI for `a9b7775` enforced the same threshold |
| Deploy on merge to `main` | After CI passes on `main`, `cd.yml` builds images, runs the live evaluation gate and calls [`release.py`](../../src/deployment/kubernetes/release.py), which migrates, rolls out, checks a live answer and restores the previous images if the check fails. Observed for `d098edb` on December 6 (deploy re-run after an IAM fix) and for `a9b7775` on December 11 (first attempt). An earlier GKE run exercised a deliberate failed-release rollback ([record](../evidence/kubernetes-gcp-20261126.md)) | None |
| Integrated preprocessing, training, evaluation | Cloud data pipeline built `synthetic-v0.3` ([record](../evidence/data-pipeline-cloud-20261128.md)); a Vertex AI Pipeline retrained on it and the validation gate accepted the candidate ([record](../evidence/retrain-synthetic-v0.3-20261129.md)); candidate and champion compared on two held-out sets ([record](../evidence/retrain-evaluation-v0.3-vs-champion-20261130.md)) | None for the observed run |
| Data/code-triggered retraining and deployment | [`retrain.yml`](../../.github/workflows/retrain.yml) starts on successful CI for `main` or by manual dispatch, but its jobs are skipped until the repository variable `MS5_ML_ENABLED` is `true`; run 48903882576 for `a9b7775` was skipped. No remote trigger-to-training-to-deployment run has been observed | Report as a limitation unless the owner enables it and a run is recorded |
| Model quality thresholds | Versioned [promotion policy](../../src/model-training/training/PROMOTION.md); the v0.3 candidate passed gate `v1` and the replacement was approved by hand after the `v2` reruns ([decision](../evidence/model-replacement-decision-20261202.md)). Every deploy also passes the live evaluation gate | None |
| Modular repo, complete README, main submission | One container per service under `src/`; `main` matches `milestone5`; the [README](../../README.md) covers the live demo, local run, tests, deployment, scaling evidence and [known issues and limitations](../../README.md#known-issues-and-limitations) | Owner submits the final revision |
| Six-minute MP4, at least 720p, problem/architecture/demo/challenges | [Storyboard](demo-script.md); a 360.02 s, 1280x720 local draft from November 26 that predates the GKE showcase | Final video with current footage, review and submission |
| 600–800 word blog post with appropriate visuals | [Draft](blog-draft.md) with a step-count chart, the data simulation, the system architecture and two demo screenshots, unpublished | Team review, Medium publication and the final URL |
| Self/peer reviews | [Contribution evidence](contribution-evidence.md) prepared | Owner's personal assessments and course forms |
| December 14 showcase: functional GCP/AWS public app and QR | Live GKE URL and QR code above | Team presentation on December 14 |
| December 15, 22:00 ET submission | [Submission checklist](submission-checklist.md) | Owner submission and confirmations |

Manual scaling is required; the HPA, multi-node availability and an iPhone application are not
additional acceptance gates in this rubric. The showcase is one zonal cluster with one node and
one PostgreSQL primary. Keep the personal iOS entry point independent of the course deployment.
