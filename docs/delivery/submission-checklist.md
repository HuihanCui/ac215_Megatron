# Final submission checklist

The source of truth is [the MS5 plan](../../PLAN.md). A checked local test is not a substitute
for a required cloud runtime observation or final submission artifact.

| Deliverable | Current evidence | Remaining acceptance |
| --- | --- | --- |
| Application | Real Step 32 QA in Compose and local Kubernetes | Final event-period URL and real cloud QA; temporary TLS/isolation passed |
| Manual scaling | Local and GKE 2 -> 3 -> 1 -> 2 with retained identity/PVC | Include recorded evidence in final video |
| CI/CD | Main CI 45908174517 passed for 6ea3f06; local/cloud rollback evidence | Recheck final commit and observe main-merge cloud release |
| Coverage | All backend services above 70% locally | Final-commit CI artifacts and current uncovered-code inventory |
| ML workflow | Clean full-data acceptance, real local release/retention/rollback, disabled remote trigger | Remote trigger-to-training-to-deployment execution; approved GPU-first session stopped on L4 stockout |
| Documentation | Setup/serving/testing/deployment docs plus this index | Final architecture, cloud commands, limitations and source links |
| Blog | [Draft](blog-draft.md), 600–800 words | Review after cloud evidence, approval and final publication URL |
| Video | [Six-minute storyboard](demo-script.md) | Six-minute 720p draft exported and inspected; final footage, playback review and publication pending |
| Showcase | Course requirement recorded in PLAN.md | Event-period URL/QR and live presentation |
| Main branch | PR #3 merged as 6ea3f06; all 17 main CI jobs passed | Recheck the submission revision after remaining cloud/delivery work |
| Self/peer review | [Contribution evidence](contribution-evidence.md) prepared from artifacts and tests | The owner supplies personal assessments and submits course forms |

Before handoff, run the public-content checker, lint/format/link checks, appropriate suites and
inspect the staged diff. Never include `.env`, `.local`, `docs/learning`, raw datasets, model
weights, real health records, tokens or private credential files in the public submission.
