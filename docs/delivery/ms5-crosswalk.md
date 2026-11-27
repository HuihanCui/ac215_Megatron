# Milestone 5 requirement crosswalk

Reviewed November 26, 2026 against the [official MS5 requirements](https://harvard-iacs.github.io/2026-AC215/milestone5/).
Implementation, observed execution and final submission are separate states. See [PLAN](../../PLAN.md)
for the ongoing acceptance checklist. Baseline main `3350fcf` passed all 17 jobs in
[CI 45915414222](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45915414222).

| Official requirement | Observed status / evidence | Work possible without a new VM | Remaining dependency |
| --- | --- | --- | --- |
| Kubernetes application | Real local QA; temporary GKE platform verified ([local](../evidence/kubernetes-local-20261126.md), [GKE](../evidence/kubernetes-gcp-20261126.md)) | Review manifests, deployment instructions and failure handling | Complete cloud application QA |
| Manual replica scaling | GKE 2 -> 3 -> 1 -> 2, retained identity and volume | Package commands/logs for the presentation | Final presentation footage |
| Unit tests per container; PR exposed-API integration | CI passes all eight application image builds and service/browser/API suites | Re-run suites and inspect reports for the submission revision | Final revision CI |
| API/backend line coverage >=70%; describe gaps | Seven backend services pass; Web gateway also exceeds the threshold ([inventory](../evidence/ms5-coverage-20261126.md)) | Archive current reports and refresh uncovered-function mapping | None for the local audit |
| Deploy on main merge | Workflow and local release/rollback implemented; GitHub cloud jobs disabled | Review configuration, auth boundary and failure paths | Actual GitHub-to-cluster execution |
| Integrated preprocessing, training, evaluation | Full synthetic local training and validated release observed ([evidence](../evidence/reconciliation-local-20261126.md)) | Preserve provenance and acceptance/rejection records | Cloud orchestration remains unobserved |
| Data/code-triggered retraining and deployment | Trigger/profile/gate code tested; remote chain not observed | Test trigger decisions and artifact rejection offline | An observed automated training-to-release run |
| Model quality thresholds | Versioned policy, real accepted and rejected candidates | Explain metrics, split isolation and failure decisions | Remote use of the same policy |
| Modular repo, complete README, main submission | Main implementation and setup/usage/limitations exist | Correct stale references; assemble source and evidence index | Final submission revision |
| Six-minute MP4, at least 720p, problem/architecture/demo/challenges | Local 360.02 s, 1280x720 draft, real Writer clip | Decode, review content, refresh footage and narration | Final content review and submission |
| 600-800 word Medium post with appropriate visuals | Unpublished article and measured latency figure | Check wording, word count, image files and measured claims | Publication approval/account and final Medium URL |
| Self/peer reviews | [Contribution evidence](contribution-evidence.md) prepared | Organize evidence and explain contributions | Owner's personal assessments and portal submission |
| December 14 showcase: functional GCP/AWS public app and QR | Earlier temporary HTTPS worked; no active final public app | Prepare visitor script, fallback explanation and booth materials | Authorized hosting window, working URL and QR |
| December 15, 22:00 ET submission | [Submission checklist](submission-checklist.md) tracks gaps | Prepare review package and final link list | Owner submission and confirmations |

## Execution order while cloud capacity is unavailable

1. Verify local delivery assets with `make delivery-check`: article word count and local images,
   full MP4 audio/video decode, six-minute review tolerance, dimensions and content hash.
2. Refresh coverage evidence from an exact green CI revision. Include JSON reports to preserve
   package paths: XML can conflate same-named training and Writer files.
3. Review the video/storyboard and blog against observed evidence. Keep local and cloud results
   distinct. Prepare an unpublished review package; do not invent missing URLs or QR codes.
4. Prepare the remaining cloud run as a separate execution gate. The course does not mandate
   L4, vLLM or Vertex; those are project choices. The latest approved session specifically
   required GPU availability before GKE/CPU Vertex work, so this audit does not authorize an
   alternative paid run or change that prerequisite.
5. After real cloud automation and public QA pass, update final media, publish approved links,
   generate the verified application QR and complete the owner-controlled course steps.

Manual scaling is required; HPA, multi-node availability and an iPhone application are not
additional acceptance gates in this rubric. Keep the personal iOS entry point independent.
