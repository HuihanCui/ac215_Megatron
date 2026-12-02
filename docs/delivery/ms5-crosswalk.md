# Milestone 5 requirement crosswalk

## December 2 Gemini deployment

The [cloud verification record](../evidence/gke-vertex-20261202.md) contains observed
scaling output and browser isolation results. Both development branches passed all 17 GitHub CI jobs at `f26a03d`. The Vertex
[deployment instructions](../../src/deployment/kubernetes/VERTEX.md) cover the current
browser application. On a fresh GKE cluster, the API returned two evidence cards with
successful Gemini intake and routing calls. Kubernetes automatically increased API Pods
from two to four under CPU load. Three, one and two ready replicas were also verified
using the manual scale command. PostgreSQL used one primary and one 10 GiB PVC.

The following November notes describe the previous self-hosted path. The Vertex deployment
does not require an L4 VM. Actual deploy-on-merge to main, automatic retraining/promotion,
and a public URL during the showcase require separate evidence.

Reviewed November 26, 2026 against the [official MS5 requirements](https://harvard-iacs.github.io/2026-AC215/milestone5/).
Implementation, observed execution and final submission are separate states. See [PLAN](../../PLAN.md)
for the ongoing acceptance checklist. Published milestone4 `ec636cd` passed all 17 jobs in
[CI 45926214354](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45926214354).
The later eight-metric/native-chart increment has local verification; check its publication CI
before treating the earlier baseline as coverage of that increment.
Main was restored at the owner's request; it is not the current implementation branch.
This resumed pass prioritizes technical acceptance; video, blog and presentation work is deferred.

| Official requirement | Observed status / evidence | Work possible without a new VM | Remaining dependency |
| --- | --- | --- | --- |
| Kubernetes application | Eight-metric rolling dataset, real Step 32 QA and retained model verified locally; temporary GKE platform verified ([local](../evidence/kubernetes-local-20261126.md), [GKE](../evidence/kubernetes-gcp-20261126.md)) | Review manifests, deployment instructions and failure handling | Complete cloud application QA |
| Manual replica scaling | GKE 2 -> 3 -> 1 -> 2, retained identity and volume | Package commands/logs for the presentation | Final presentation footage |
| Unit tests per container; PR exposed-API integration | CI passes all eight application image builds and service/browser/API suites | Re-run suites and inspect reports for the submission revision | Final revision CI |
| API/backend line coverage >=70%; describe gaps | Seven backend services pass; Web gateway also exceeds the threshold ([inventory](../evidence/ms5-coverage-20261126.md)) | Archive current reports and refresh uncovered-function mapping | None for the local audit |
| Deploy on main merge | Workflow and local release/rollback implemented on milestone4; absent from restored default main and disabled | Review configuration, auth boundary and failure paths | Owner authorization for workflow publication to main, funded target and actual GitHub-to-cluster execution |
| Integrated preprocessing, training, evaluation | Full synthetic local training and validated release observed ([evidence](../evidence/reconciliation-local-20261126.md)) | Preserve provenance and acceptance/rejection records | Cloud orchestration remains unobserved |
| Data/code-triggered retraining and deployment | Trigger/profile/gate code tested; remote chain not observed | Test trigger decisions and artifact rejection offline | An observed automated training-to-release run |
| Model quality thresholds | Versioned policy, real accepted and rejected candidates | Explain metrics, split isolation and failure decisions | Remote use of the same policy |
| Modular repo, complete README, main submission | Implementation and setup/usage/limitations are maintained on milestone4 | Correct stale references; assemble source and evidence index | Owner authorization before changing main; final submission revision |
| Six-minute MP4, at least 720p, problem/architecture/demo/challenges | Local 360.02 s, 1280x720 draft, real Writer clip | Decode, review content, refresh footage and narration | Final content review and submission |
| 600-800 word Medium post with appropriate visuals | Unpublished article and measured latency figure | Check wording, word count, image files and measured claims | Publication approval/account and final Medium URL |
| Self/peer reviews | [Contribution evidence](contribution-evidence.md) prepared | Organize evidence and explain contributions | Owner's personal assessments and portal submission |
| December 14 showcase: functional GCP/AWS public app and QR | Earlier temporary HTTPS worked; no active final public app | Prepare visitor script, fallback explanation and booth materials | Authorized hosting window, working URL and QR |
| December 15, 22:00 ET submission | [Submission checklist](submission-checklist.md) tracks gaps | Prepare review package and final link list | Owner submission and confirmations |

## Execution order while cloud capacity is unavailable

1. Completed in this resumed pass: upgrade the existing local kind deployment to the rolling
   eight-metric dataset, preserve account credentials and the accepted model, and verify a real
   Step 32 answer. The ordinary history question returned two cards in 51.378 seconds.
2. Completed: refresh coverage evidence from ec636cd's green CI. Include JSON reports to preserve
   package paths: XML can conflate same-named training and Writer files. These reports do not
   cover the later uncommitted source increment.
3. Next independent local task: review the exact automation configuration and failure gates
   against the final deployment plan, without enabling repository flags or provisioning resources.
4. Prepare the remaining cloud run as a separate execution gate. The course does not mandate
   L4, vLLM or Vertex; those are project choices. The latest approved session specifically
   required GPU availability before GKE/CPU Vertex work, so this audit does not authorize an
   alternative paid run or change that prerequisite.
5. After authorized workflow publication to main and real cloud automation/public QA pass,
   select the final source revision and event-period hosting. Return to the deferred media,
   QR and owner-controlled course steps separately.

Manual scaling is required; HPA, multi-node availability and an iPhone application are not
additional acceptance gates in this rubric. Keep the personal iOS entry point independent.
