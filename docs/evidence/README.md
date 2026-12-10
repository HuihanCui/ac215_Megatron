# Verification evidence index

Evidence must identify the environment, commit/build state, data scope, observed result and
limits. All current runtime records use synthetic users. Raw responses and credentials remain
in ignored local directories; these summaries contain only publishable aggregate observations.

| Evidence | Environment | What it establishes | What it does not establish |
| --- | --- | --- | --- |
| [Model comparison on the live evaluation](model-comparison-20261206.md) | Local API and PostgreSQL, Vertex AI, model-agnostic harness | Gemini 3.5 Flash-Lite 128/133 (96.2%) at p95 4.58 s and $1.65 per 1,000 requests; Flash equal on accuracy (paired p = 1.0) at 4.8 times the cost; gpt-oss-120b 112/133; failure causes and list prices with SKUs | Models outside this pipeline, run-to-run variation, open-weight models other than gpt-oss on Vertex |
| [First continuous-delivery release to GKE](cd-first-release-20261206.md) | GitHub Actions on `main` (`d098edb`), GKE `healthops-ms5-cd` | Live evaluation gate and image build passed; the deploy passed after an IAM-condition correction; running digests match the built images; Cloud Trace holds the release check's request; OAuth and MCP at the GKE origin after a configuration change, with each tool call as a span in Cloud Trace | The gate's aggregate figures (in a run artifact), a hosted agent's own connection to GKE |
| [Classroom demo updated to the MCP release](classroom-update-20261206.md) | QR-code classroom VM behind Cloud Run, commits `2d568c4` then `0c2acb8` | Migration `0009`, container swaps with rollback copies, a real answer through the public URL (1.86 s, two cards), the full OAuth and MCP flow at the public origin including a journal write and delete, and the routing-header fix after which ChatGPT listed the tools | Load, Cloud Trace on the VM |
| [Live assistant evaluation, 133 cases](live-eval-20261205.md) | Local API and PostgreSQL, Vertex Gemini 3.5 Flash-Lite, revision of 2026-12-05 | 126/133 cases passed (Wilson 95% 89.5% to 97.4%); p50 2.15 s and p95 4.46 s over 150 requests; per-bank results and the cause of each failure | Latency through the public gateway, run-to-run variation (one run), answer wording beyond the scored fields |
| [Gemini latency on the public demo](gemini-public-latency-20261204.md) | Public classroom demo, Vertex Gemini 3.5 Flash-Lite | Median 1.70 s on the two serving-comparison questions; per-stage spans showing two model calls on the fast path | The current router revision, equal-settings model comparison |
| [Serving comparison](serving-l4-comparison-20261126.md) | One isolated L4, deleted after testing | Actual vLLM/LoRA and Ollama/merged-Writer question timings and accepted outputs | Framework-only speed, concurrent load capacity, clinical quality |
| [Coverage inventory](ms5-coverage-20261210.md) | Local service suites; training in Linux | Current local coverage, untested functions and linked green CI | Successful cloud delivery |
| [Kubernetes baseline](kubernetes-local-20261126.md) | Local kind cluster and Mac Ollama | Bootstrap, real Writer QA, idempotency and replica scaling | Public cloud hosting, network-policy enforcement or multi-node availability |
| [Release and gate increment](ms5-release-gate-20261126.md) | Local kind, isolated test DB and Linux training | Shared admission, public-gateway boundaries, rollback, scoped RBAC and ML gate checks | Cloud federation, accepted production candidate or cloud model rollout |

The official target is [Milestone 5](https://harvard-iacs.github.io/2026-AC215/milestone5/).
Final public URL/QR, cloud CD runs, automatic training/promotion, final video/blog links
and submission confirmations are still pending. Do not replace those observations with mocks.

- [Isolated GKE validation](kubernetes-gcp-20261126.md): real HTTPS, synthetic browser, network policy, replica scaling and failed-release rollback; cloud Writer QA blocked by L4 stockout.

- [Local reconciliation evaluation](reconciliation-local-20261126.md): full synthetic training, dirty-source rejection, clean-source acceptance and real local model release/retention/rollback.

Retraining on `synthetic-v0.3` (criteria and procedure: [docs/model-replacement.md](../model-replacement.md)):

| Evidence | Environment | What it establishes | What it does not establish |
| --- | --- | --- | --- |
| [Cloud data pipeline](data-pipeline-cloud-20261128.md) | vLLM on one L4 VM, four Vertex custom jobs | `raw-v2`, `canonical-v0.2`, `synthetic-v0.3` built and registered in DVC; run times and list-price costs | Cloud Run GPU serving (not granted), the 3-hour estimate |
| [synthetic-v0.3 checks](synthetic-v0.3-checks.md) | Local, from the DVC data | Cohort sizes, schedule diversity (11 event names), context distribution, missingness and device bias against v0.2 | Realism of the schedules |
| [Retraining run](retrain-synthetic-v0.3-20261129.md) | Vertex AI Pipeline, L4 | Candidate `w14` of run `20261129T221845Z`; gate `v1` accepted with the champion re-evaluated on the same validation users | Policy `v2` (attribution, narrower coverage band) |
| [Two held-out comparisons](retrain-evaluation-v0.3-vs-champion-20261130.md) | Vertex custom jobs | Candidate and champion on v0.3 validation users and on the frozen v0.2 test users: MAE, coverage, width | Attribution on the same users |
| [Replacement decision](model-replacement-decision-20261202.md) | Review of the records above, plus the v2 reruns of 2026-12-02 | Every criterion measured, attribution on the same users for both models, approval by hand (the v2 gate cannot read the run's pre-v2 evidence) | A formal v2 gate acceptance |
| [Replacement on Cloud Run and the classroom VM](model-replacement-cloud-20261203.md) | Cloud Build, Cloud Run us-east4, VM `healthops-classroom-dec26` | `reconcile-model.json`, the demo artifact lock and both API images point at the v0.3 bundle; Cloud Run revision `00024-rqq` and the classroom `demo-api` container reference it; the public classroom Assistant returned the v0.3 version in a reconciliation card; two build fixes; the bundle published as release `reconciliation-v0.3-models-v1` (separate from `ms4-models-v1`) | The independent Cloud Run served-version probe (requires a ready service and a valid synthetic account token) |


The implementation was merged through [PR #2](https://github.com/HuihanCui/ac215_Megatron/pull/2)
as c2e105a. [Main CI 45906616002](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45906616002)
passed all 17 jobs. Main CD and ML workflow runs were skipped by disabled flags, not cloud-verified.

- [Follow-up cloud capacity check](cloud-capacity-20261126.md): the second approved session
  stopped at the GPU-first prerequisite; all three permitted zones returned L4 stockout.
  GKE, Vertex training and cloud workflow activation were not attempted.

The bounded-wait correction was merged through [PR #3](https://github.com/HuihanCui/ac215_Megatron/pull/3)
as 6ea3f06. [Main CI 45908174517](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45908174517)
passed; cloud enable variables remain unset.
