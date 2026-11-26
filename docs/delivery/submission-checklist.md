# Final submission checklist

The source of truth is [the MS5 plan](../../PLAN.md). A checked local test is not a substitute
for a required cloud runtime observation or final submission artifact.

| Deliverable | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Application | Real Step 32 QA in Compose and local Kubernetes | Final event-period URL and real cloud QA; temporary TLS/isolation passed |
| Manual scaling | Local and GKE 2 -> 3 -> 1 -> 2 with retained identity/PVC | Include recorded evidence in final video |
| CI/CD | Local suites, actionlint, release/rollback logic | Green final-commit CI and observed main-merge cloud release |
| Coverage | All backend services above 70% locally | Final-commit CI artifacts and current uncovered-code inventory |
| ML workflow | Compiled graph, full-data numerical pass with provenance rejection, disabled trigger/release | Remote trigger execution, clean accepted candidate and verified serving deployment |
| Documentation | Setup/serving/testing/deployment docs plus this index | Final architecture, cloud commands, limitations and source links |
| Blog | [Draft](blog-draft.md), 600–800 words | Review after cloud evidence, approval and final publication URL |
| Video | [Six-minute storyboard](demo-script.md) | Record, export >=720p MP4, inspect and publish |
| Showcase | Course requirement recorded in PLAN.md | Event-period URL/QR and live presentation |
| Main branch | Current work remains uncommitted on milestone4 | Reviewed final main commit and required checks |
| Self/peer review | Contribution evidence can be compiled from commits/tests | The owner supplies personal assessments and submits course forms |

Before handoff, run the public-content checker, lint/format/link checks, appropriate suites and
inspect the staged diff. Never include `.env`, `.local`, `docs/learning`, raw datasets, model
weights, real health records, tokens or private credential files in the public submission.
