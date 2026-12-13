# Contribution evidence for course review

Use this index to prepare the course self/peer assessment. It records inspectable artifacts,
not personal ratings or a claim that commit authorship alone measures contribution. The owner
must supply their assessment, verify teammate contributions and submit the official forms.
No forms have been submitted by this workflow.

| Work area | Reviewable evidence | Verification and limits |
| --- | --- | --- |
| Browser demonstration | MS4 commits `fc59239`, `a3727ea`; `src/web-frontend` and the demo initializer | Real local Step 32 question, synthetic identity, evidence cards; separate personal iOS entry point |
| Shared serving/timing | `healthops/assistant/model.py`, `timing.py`, Swift timing contracts; L4 comparison report | vLLM/LoRA and Ollama/Q4 real runs; 74 native Swift tests; framework/precision differences documented |
| Kubernetes and isolation | `src/deployment/kubernetes`, local and GKE evidence reports | HTTPS, allowed/denied network paths, scaling and bad-image rollback observed; temporary cloud model QA unavailable |
| CI and container verification | Commit `4f77d1f`; [CI run 45902977466](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45902977466) | All 17 jobs passed, eight image builds, backend coverage gates and browser/API journeys |
| ML validation/release | `training/promotion.py`, `champion.py`, workflow artifact consumer and release controls | Dirty rejection and clean full-data acceptance; real local release, code-only retention and rollback; remote workflow pending |
| Delivery communication | Architecture document, evidence index, [illustrated blog draft](blog-draft.md) (problem, data, approach, architecture, results, demo), six-minute local video draft | Draft media and explicit limitations; final publication, event URL/QR and human review pending |

When preparing the assessment, describe the actual work you and teammates performed, decisions
you can explain, and assistance used. Link to the relevant diff or test evidence. Do not infer
personal effort percentages, peer ratings, meeting attendance or presentation participation
from these technical records. The final main branch and published deliverables still require
completion of the remaining gates in PLAN.md.
