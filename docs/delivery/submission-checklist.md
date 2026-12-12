# Final submission checklist

Status on December 11, 2026, against the
[official Milestone 5 requirements](https://harvard-iacs.github.io/2026-AC215/milestone5/).
The [requirement crosswalk](ms5-crosswalk.md) maps each requirement to its evidence. A passing
local test does not replace an observed cloud run or a submitted course artifact.

| Deliverable | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Application | Public GKE showcase at <https://8-232-168-238.sslip.io> (cluster `healthops-ms5-cd`, us-central1-a), synthetic data only, deployed by continuous delivery from `main` `a9b7775`. On December 11 a device-comparison question returned a "Cross-device model estimate" evidence card from the model bundled in the API image | Keep the showcase running and check it on December 14 |
| Manual scaling | GKE `kubectl scale` to 3, 1 and 2 ready API replicas; the HPA raised the API from 2 to 4 Pods under CPU load ([record](../evidence/gke-vertex-20261202.md)); an earlier GKE run scaled 2 -> 3 -> 1 -> 2 with retained identity and volume ([record](../evidence/kubernetes-gcp-20261126.md)) | Show the recorded evidence in the final video |
| CI/CD | `main` `a9b7775`: [CI 48903551661](https://github.com/HuihanCui/ac215_Megatron/actions/runs/48903551661) passed all 18 jobs; [CD 48903882628](https://github.com/HuihanCui/ac215_Megatron/actions/runs/48903882628) (images -> eval-gate -> deploy) passed on its first attempt: gate PASS at 127/133 (95.5%) against the 94.7% baseline, 0 regressed and 1 fixed (McNemar p = 1.000), p95 3.70 s against a 6.68 s limit; the deploy reported a release with no rollback. The first CD release, on December 6, is [recorded](../evidence/cd-first-release-20261206.md) | None |
| Coverage | Every backend service enforces a 70% line threshold in CI. The [inventory](../evidence/ms5-coverage-20261210.md) from CI 48611313946 (`8232779`) lists 80.05% to 99.62% per service and the functions with uncovered lines | The function list predates the router change in `373f210`; main CI for `a9b7775` enforced the same threshold |
| ML workflow | Cloud data pipeline built `synthetic-v0.3` ([record](../evidence/data-pipeline-cloud-20261128.md)); a Vertex AI Pipeline retrained on it and the validation gate accepted the candidate ([record](../evidence/retrain-synthetic-v0.3-20261129.md)); the replacement was approved by hand ([decision](../evidence/model-replacement-decision-20261202.md)) and the API image ships that checksum-pinned model | Automated retraining ([`retrain.yml`](../../.github/workflows/retrain.yml)) is skipped until the repository variable `MS5_ML_ENABLED` is `true`; run 48903882576 for `a9b7775` was skipped. No remote trigger-to-training-to-deployment run has been observed; report this as a limitation unless one is run and recorded |
| Documentation | [README](../../README.md) with the live link and QR code, deploy paths, scaling evidence and [known issues and limitations](../../README.md#known-issues-and-limitations); [evidence index](../evidence/README.md); [Vertex GKE runbook](../../src/deployment/kubernetes/VERTEX.md) | Final link review before submission |
| Blog | [Draft](blog-draft.md), 600–800 words, unpublished | Owner review, Medium publication and the final URL |
| Video | [Six-minute storyboard](demo-script.md); a 360-second 1280x720 local draft from November 26, which predates the GKE showcase | Final six-minute video with current footage, full playback review and submission |
| Showcase | Live GKE URL; the README link and [QR code](../screenshots/web-demo/showcase-qr.png) point at it | Team presentation on December 14 |
| Main branch | `main` is `a9b7775` ("Merge milestone5 into main"), with the same tree as `milestone5` at `373f210` | Owner submits the final revision |
| Self/peer review | [Contribution evidence](contribution-evidence.md) prepared from artifacts and tests | The owner supplies personal assessments and submits the course forms |
| Submission | This checklist and the [crosswalk](ms5-crosswalk.md) | Owner submission by December 15, 22:00 ET |

Before handoff, run the public-content checker, lint/format/link checks, appropriate suites and
inspect the staged diff. Never include `.env`, `.local`, `docs/learning`, raw datasets, model
weights, real health records, tokens or private credential files in the public submission.
