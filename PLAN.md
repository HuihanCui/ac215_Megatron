# HealthOps Milestone 5 implementation and acceptance plan

Updated: 2026-11-26. This is the execution plan for the final project, based on the
[official Milestone 5 requirements](https://harvard-iacs.github.io/2026-AC215/milestone5/)
and the implemented repository. Checkboxes require evidence, not configuration alone.
All ongoing development, including Milestone 5, stays on `milestone4`. Do not create new
`codex/` branches or merge/push changes to `main` without a new explicit user request.
Any course requirement to submit from `main` is a later handoff decision, not authorization
to change that branch.
The [requirement crosswalk](docs/delivery/ms5-crosswalk.md) separates official criteria from
project choices and identifies work that can continue without cloud capacity.

## Boundaries

- Public demonstrations, fixtures, CI, benchmarks and model evaluation use synthetic data.
- Preserve the separate personal iOS/cloud entry point and its real records. Do not migrate,
  upload, export or reconfigure that environment as part of the course deployment.
- Retain the existing Git stash. Never publish local notes, credentials, datasets or weights.
- The temporary L4 comparison is complete and cleaned up. The user approved the isolated
  two-hour GKE/L4/HTTPS validation in CLOUD_PLAN.md with a $5 allowance on 2026-11-26.
  A second $5, two-hour session was approved with a GPU-first condition and CPU Vertex training.
  All three approved us-central1 zones returned L4 stockout; GKE/training were not started.
  See `docs/evidence/cloud-capacity-20261126.md`. Longer hosting or another session needs approval.
- vLLM is a shared API backend for Web and iOS. Select the final serving configuration
  using observed compatibility, quality, latency and cost; do not assume it is faster.

## 1. Close the serving experiment

- [x] Implement the shared vLLM adapter, optional server timings and client contracts.
- [x] Verify pinned Qwen3-8B HF and Step 32 LoRA artifact hashes.
- [x] Start the approved isolated L4 and complete one real synthetic vLLM Writer answer.
- [x] Complete repeated same-GPU vLLM/Ollama comparison, including tokens and server timings.
- [x] Record output checks, precision/cache/concurrency limitations and serving decision.
- [x] Delete the temporary VM and disk; verify cleanup and preserve the local demo.

### Shared vLLM configuration follow-up (2026-11-29)

- [x] Make the vLLM demo select both BF16 base routing and the Step 32 LoRA Writer.
- [x] Add an opt-in non-demo API configuration for iOS and preserve shared timing fields.
- [x] Prevent the Ollama embedder from inheriting a vLLM chat URL; retain explicit embeddings.
- [x] Verify local contracts, Make exports, Compose resolution and full backend regression.
- [x] On a separately authorized GPU session, verify the updated end-to-end synthetic flow
  and bounded concurrency (baseline one, then two/four as memory permits).
  Evidence: [21/21 measured requests passed](docs/evidence/vllm-concurrency-20261129.md).
- [x] Finish the owner's manual GPU Demo review and verify cleanup of session 1129b.
  Cleanup completed after the owner requested early shutdown; RAG answer-quality issues
  from that review remain open in the dedicated follow-up below.

The next test is for functional correctness, memory and concurrent capacity. The owner
has removed a matched-quantization speed comparison from the immediate scope. BF16 base
plus the verified Step 32 LoRA remain the selected test artifacts. No new cloud session
was started for this configuration increment. A subsequent owner-approved $3 session
was attempted on 2026-11-29 but blocked by project-wide GPU quota (limit 1, usage 1).
All new resources were cleaned up; the follow-up remains unchecked. See
[the quota and cleanup evidence](docs/evidence/vllm-quota-20261129.md).
The owner subsequently authorized requesting global quota 2 and resuming within the
same $3 budget after approval. Google denied this request on 2026-11-29; global
quota remains 1. Actual global and regional capacity must be checked before provisioning.

## 2. Audit final acceptance and establish reproducible tests

- [x] Inventory all containers, current test coverage, deployment and ML workflow gaps.
  Current coverage/function gaps are in `docs/evidence/ms5-coverage-20261126.md`.
- [x] Enforce at least 70% line coverage for API and backend code; document uncovered modules.
  Evidence: `docs/evidence/ms5-coverage-20261126.md`; CI run 45902977466 passed the gates.
- [x] Keep unit tests for every application container and exposed-HTTP integration tests on PRs.
  CI defines push/PR jobs for all services, API HTTP integration and the real browser journey.
- [x] Validate all build, lint, policy, contract and synthetic browser journeys locally and in CI.
  Published `milestone4` commit ec636cd: CI 45926214354 passed all 17 jobs. The subsequent
  eight-metric/native-chart increment has local tests; its publication CI must be checked separately.
  Earlier main CI is historical evidence: main has since been restored at the owner's request.
- [x] Preserve a one-command local demo with real-model and authenticated synthetic data checks.
  `make web-demo` verifies a real Step 32 answer. The browser now enters the synthetic demo
  automatically with no Account/token form; a fresh browser QA returned two cards in 47.412 s.

- [x] Refresh the synthetic browser history to a rolling 30-day window ending today in
  America/New_York, with independent source variability/gaps. Local clock-controlled,
  transaction/isolation and browser tests passed; `make web-demo` completed a real Step 32
  answer for November 20-26 after upgrading the existing account, now using the v3 eight-metric
  generator. The date axis refreshes through the authenticated API even with read-only manifests.

### RAG demonstration follow-up (2026-11-29)

The [manual audit](docs/evidence/rag-manual-audit-20261129.md) found missing embedding
configuration, an empty demo reference index and four failed reference routes. This
is separate from the successful numerical-history/Writer concurrency validation. The follow-up
implementation and targeted live checks are recorded in the same evidence report; multilingual
generalization and retrieval relevance beyond those cases remain unmeasured.

- [x] Connect a separate embedding endpoint and ingest reviewed sources into the synthetic demo.
- [x] Distinguish unavailable knowledge dependencies from a valid retrieval with no matches.
- [x] Correct the observed reference-route/language failures while preserving medical boundaries.
- [x] Verify real retrieved reference cards, citations and quotation limits in the browser.

### RAG answer quality: owner review failed (2026-11-29)

The owner observed an overlapping_intervals answer containing unrelated ECG textbook passages
and the entire warning glossary. Previous checks established routing, retrieval execution and
quotation fidelity, not sufficient relevance or usability. RAG product acceptance remains open.

- [x] Define a focused scope around HealthOps data interpretation, provider definitions and
  experimental-model limitations; keep general health education secondary.
- [x] Resolve known warning identifiers directly from the authoritative glossary, outside
  broad medical-vector search; retain provenance and unknown-code handling.
- [x] Split project guidance into focused sections and constrain retrieval by topic/source;
  evaluate relevance and rejection of tangential passages on paraphrases, not only exact queries.
- [x] Produce a short direct answer with relevant evidence; collapse source excerpts and avoid
  repeating the same source/disclaimer for every passage. Preserve quotation and medical boundaries.
- [x] Require answer relevance, useful brevity, and absence of unrelated ECG content in the
  screenshot regression, alongside citation fidelity and medical-refusal controls.

Implementation and targeted local acceptance are recorded in
[the focused-reference evidence](docs/evidence/rag-focused-local-20261129.md).
Owner review of the revised experience and broad multilingual relevance remain pending.

## 3. Kubernetes deployment

- [x] Implement Kubernetes resource rendering and a reproducible local deployment command.
  Cloud image publication and release automation remain in section 4.
- [x] Include frontend, API, database/migration initialization and an explicit model endpoint.
- [ ] Configure health probes, resource bounds, secrets, synthetic identity and network boundaries.
  Probes, resource bounds, shared PostgreSQL admission and public gateway are implemented;
  cloud HTTPS and packet-level service isolation now passed; model ingress remains unverified
  because no L4 capacity was available.
- [x] Validate manifests and run the application on a local test cluster.
  Evidence: `docs/evidence/kubernetes-local-20261126.md`; real-model QA and local scaling passed.
- [x] Prepare a concrete GCP deployment, estimated cost and teardown procedure for approval.
  `src/deployment/kubernetes/CLOUD_PLAN.md`; approved session completed and cleaned up;
  real cloud model QA remains blocked by L4 stockout.
- [ ] Deploy the approved isolated course environment; verify real model QA via the public URL.
- [x] Demonstrate replica scale-up and scale-down with commands and observed logs/screenshots.
  Real GKE 2 -> 3 -> 1 -> 2 and persistent identity/volume verified; see
  `docs/evidence/kubernetes-gcp-20261126.md`.
- [ ] Generate the showcase QR code for the verified public URL.

## 4. Continuous delivery

Current execution prerequisite: `cd.yml` and `retrain.yml` exist on `milestone4`, while the
restored default `main` does not contain these workflows. Both listen for successful main CI
and require explicit repository enable flags. Branch placement, identities and a funded
target must be authorized before claiming an observed GitHub deployment. Do not change main
or enable billable automation merely to satisfy the checklist.

- [ ] Build immutable images only after required tests pass.
  `cd.yml` is implemented and actionlint-validated; registry execution remains pending.
- [ ] Add least-privilege cloud authentication and deployment configuration without stored keys.
  Course-only CD WIF identities and scoped RBAC were created; actual GitHub token exchange
  and remote execution remain unverified. Separate ML federation/grants are not configured.
- [ ] Deploy verified updates on merge to `main`, with readiness checks and failure handling.
- [ ] Exercise a successful delivery and an unsuccessful rollout/rollback in the course environment.
- [ ] Document required repository settings, cloud identities and deployment evidence.

## 5. Automated ML workflow and promotion

- [x] Reuse the existing preprocessing, training and evaluation pipeline; inspect real outputs.
  Clean committed-source 5,000-user CPU run passed the unchanged gate and local kind release;
  see `docs/evidence/reconciliation-local-20261126.md`.
- [x] Define versioned validation thresholds and machine-readable candidate evaluation.
  `training/promotion-policy-v1.json`, `promotion.py` and `PROMOTION.md`.
- [x] Reject missing, non-finite, failed or regressing candidates before model promotion.
  Controlled acceptance/rejection tests and real tiny smoke-model rejection pass;
  dirty-source rejection and a subsequent clean-source acceptance were both observed.
- [ ] Connect new synthetic data/code changes to retraining with reproducible provenance.
  Trigger, champion snapshot/re-evaluation and guarded release are implemented and tested
  locally; fixed CPU/L4 profiles keep image and worker hardware consistent. The workflow
  remains disabled: the newly approved session failed its GPU-capacity prerequisite before
  any GKE or Vertex work. Remote execution is still unverified. Submission-side waiting
  now requests cancellation at 90 minutes; terminal cloud-job cleanup still needs verification.
- [x] Promote only accepted artifacts and deploy them through the controlled serving path.
  Real accepted model, code-only retention and failed-image rollback verified in local kind;
  cloud automation remains a separate unchecked acceptance item.
- [ ] Test orchestration and both accept/reject paths locally; run approved cloud validation.
- [ ] Record one observed end-to-end trigger-to-validation-to-deployment run.

## 6. Final delivery materials

- [x] Update the README, architecture, setup, deployment, usage, limits and testing guide.
  Runtime/automation limitations and the separate iOS entry point are explicit.
- [x] Maintain an evidence index distinguishing mocks, local execution and cloud execution.
  `docs/evidence/README.md`; pending cloud observations remain explicit.
- [ ] Prepare a six-minute demo script/storyboard and an MP4 of at least 720p.
  Six-minute 1280x720 local draft exported and decoded; `make delivery-check` verifies
  local media and blog assets. Final content review, footage refresh and submission remain pending.
- [x] Draft a 600–800 word general-audience blog with accurate visuals and measured claims.
  Draft and rendered aggregate latency figure are prepared; partial cloud results are included.
  Publication remains pending.
- [ ] Obtain publication approval and record the final blog/video/public application links.
- [x] Prepare contribution evidence for self/peer forms; the user supplies personal assessments.
  `docs/delivery/contribution-evidence.md`; personal forms and submission remain pending.
- [ ] Verify final `main` commit, CI/CD status and submission checklist before the deadline.
  Main is restored at b335972 (tree equal to pre-agent-merges 941dc00); implementation is on
  milestone4. Publishing the final implementation to main requires a new explicit owner request.
  Actual cloud CD and final submission remain pending.

## Resumed technical acceptance, excluding presentation work

- [x] Verify the eight-metric rolling dataset and retained reconciliation model through the
  existing local Kubernetes deployment, including real Step 32 QA and identity preservation.
  See `docs/evidence/kubernetes-local-20261126.md`: complete two-card answer in 51.378 seconds.
- [x] Refresh the coverage inventory from published milestone4 CI ec636cd; distinguish those
  artifacts from the subsequent uncommitted implementation and its local checks.
- [ ] Complete cloud application QA with a live public endpoint and model network boundary.
- [ ] Observe GitHub authentication, immutable image build, deployment and failure recovery.
- [ ] Observe an actual data/code trigger through training, quality evaluation and release.
- [ ] Prepare the final source revision and event-period hosting after owner authorization.

Video, blog publication, personal reviews and presentation/QR packaging are deferred for this
resumed technical pass. They remain final course obligations, not silently completed items.

## Completion rule

Do not mark the project complete while required runtime evidence or delivery artifacts are
missing. Continue independent implementation and validation while awaiting specific approvals.
Record each completed item with its test or artifact path. Human participation (personal
assessments, event attendance, approval or course submission) must remain explicitly pending
until performed; do not fabricate completion.


## Current browser refinement

- [x] Add high-contrast source colors, point tooltips and whole-source highlighting, including
  keyboard focus and touch selection; verify desktop and mobile layouts.
- [x] Collapse submitted/cancelled clarification controls and retain a compact scope summary.
- [x] Connect the accepted CPU reconciliation checkpoint to the local Demo and verify the
  accuracy-question -> date clarification -> real reconciliation -> Step 32 answer journey.
  The result compares readings with an experimental estimate, not proven device accuracy.

- [x] Extend the rolling demo to all eight API metrics with realistic source availability,
  and adapt point selection/source highlighting to the native SwiftUI Overview. Simulator
  build and 75 Swift tests passed; physical-device gesture acceptance remains unverified.

### MS4 fresh-machine follow-up (2026-11-28)

- [x] Replace the default host-Ollama prerequisite with a pinned CPU model container.
- [x] Implement checksum-verified downloads, model caching and containerized smoke execution.
- [x] Preserve full Step 32 Writer and accepted reconciliation; no fallback substitution.
- [x] Finish real CPU model smoke and document its observed performance (192.392 s, generated Step 32 answer and two cards; local artifact mirror).
- [ ] Obtain course/team approval for existing repository visibility and model release.
- [ ] Publish the model assets and verify anonymous startup from empty volumes.

The last two items remain a prerequisite for claiming the fresh-clone entry is complete.
No cloud VM, vLLM migration or Kubernetes stage is included in this follow-up.


### Reference presentation follow-up (2026-11-29)

- [x] Replace unpublished project GitHub navigation with an authenticated local source viewer.
- [x] Explain intentional Writer bypass for source excerpts without weakening quotation checks.
- [x] Size short user bubbles to their content and wrap long text on desktop and mobile.
- [x] Verify real synthetic CPU reference QA, local document viewing and browser layout.
