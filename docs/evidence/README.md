# Verification evidence index

Evidence must identify the environment, commit/build state, data scope, observed result and
limits. All current runtime records use synthetic users. Raw responses and credentials remain
in ignored local directories; these summaries contain only publishable aggregate observations.

| Evidence | Environment | What it establishes | What it does not establish |
| --- | --- | --- | --- |
| [Serving comparison](serving-l4-comparison-20261126.md) | One isolated L4, deleted after testing | Actual vLLM/LoRA and Ollama/merged-Writer question timings and accepted outputs | Framework-only speed, concurrent load capacity, clinical quality |
| [Coverage inventory](ms5-coverage-20261126.md) | Local service suites; training in Linux | Current local coverage, untested functions and linked green CI | Successful cloud delivery |
| [Kubernetes baseline](kubernetes-local-20261126.md) | Local kind cluster and Mac Ollama | Bootstrap, real Writer QA, idempotency and replica scaling | Public cloud hosting, network-policy enforcement or multi-node availability |
| [Release and gate increment](ms5-release-gate-20261126.md) | Local kind, isolated test DB and Linux training | Shared admission, public-gateway boundaries, rollback, scoped RBAC and ML gate checks | Cloud federation, accepted production candidate or cloud model rollout |

The official target is [Milestone 5](https://harvard-iacs.github.io/2026-AC215/milestone5/).
Final public URL/QR, cloud CD runs, automatic training/promotion, final video/blog links
and submission confirmations are still pending. Do not replace those observations with mocks.

- [Isolated GKE validation](kubernetes-gcp-20261126.md): real HTTPS, synthetic browser, network policy, replica scaling and failed-release rollback; cloud Writer QA blocked by L4 stockout.

- [Local reconciliation evaluation](reconciliation-local-20261126.md): full synthetic training, dirty-source rejection, clean-source acceptance and real local model release/retention/rollback.


The implementation was merged through [PR #2](https://github.com/HuihanCui/ac215_Megatron/pull/2)
as c2e105a. [Main CI 45906616002](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45906616002)
passed all 17 jobs. Main CD and ML workflow runs were skipped by disabled flags, not cloud-verified.

- [Follow-up cloud capacity check](cloud-capacity-20261126.md): the second approved session
  stopped at the GPU-first prerequisite; all three permitted zones returned L4 stockout.
  GKE, Vertex training and cloud workflow activation were not attempted.

The bounded-wait correction was merged through [PR #3](https://github.com/HuihanCui/ac215_Megatron/pull/3)
as 6ea3f06. [Main CI 45908174517](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45908174517)
passed; cloud enable variables remain unset.
