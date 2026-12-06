# Milestone 5 progress

## Current state — 2026-11-26

The execution checklist is [PLAN.md](PLAN.md). The local MS4 baseline is commit
`a3727eaea668691d691c4c99ef125073efd32751`; subsequent serving and MS5 changes remain
uncommitted. Preserve the existing stash and all ignored local artifacts.

### Active work

1. Completed the same-L4 comparison and verified temporary VM/disk deletion.
2. Audit coverage and Kubernetes/continuous-delivery/ML-promotion gaps.
3. Implement the next unmet acceptance criterion, with reproducible tests and evidence.

### Verified this increment

- The original synthetic L4 VM could not start because of regional capacity. The user
  approved one isolated temporary L4, limited to two hours with automatic STOP and deletion.
- Verified all pinned HF base files and Step 32 LoRA files, plus the Ollama GGUF manifest
  and blobs. No personal records or cloud database were used.
- vLLM 0.32.0 loaded Qwen3-8B BF16 plus rank-16 Step 32 LoRA on a 24 GB L4. Fixed the
  removed request-logging flag in the Compose recipes to `--no-enable-log-requests`.
- One synthetic end-to-end smoke answer and eight serial benchmark answers succeeded:
  two warmup requests and six measured requests. Measured client median 15.761 s,
  minimum 14.511 s, maximum 16.980 s. Server TTFT/queue/generation/ITL metrics reached the API.
- The smoke answer's 1 bpm endpoint change matched both synthetic source cards.
- Targeted API protocol, benchmark guard and preflight tests: 21 passed. Compose parsing
  and lint passed; formatter corrections applied to the new benchmark helpers.

### Pending evidence / limitations

- Ollama measured median 8.535 s (6/6 accepted), versus vLLM 15.761 s (6/6 accepted). Keep Ollama as default; see [the measured evidence](docs/evidence/serving-l4-comparison-20261126.md).
- Compute API confirmed temporary VM and disk absent at 19:14 UTC; the three original GPU VMs remain stopped. The benchmark API was removed; the regular demo remains healthy.
- Local kind v0.33.0 / Kubernetes v1.37.0 cluster is ready in an isolated kubeconfig. No cloud cluster exists.
- Native macOS training tests abort because PyTorch and LightGBM load duplicate OpenMP runtimes. Verify the Linux container rather than enabling the unsafe duplicate-library override.
- BF16 vLLM versus Q4_K_M Ollama compares deployed configurations, not framework-only speed.
- Warm repeated questions reuse caches; this is not a diverse workload or concurrency study.
- Local Kubernetes deployment is verified. Cloud delivery and model promotion remain pending.
- No new cloud deployment, training expenditure or publication has been authorized.
- Final showcase/video/blog/submission requirements remain pending, not completed by code alone.

Raw synthetic responses, credentials, model logs and timings remain under ignored `.local/`.
Chinese code walkthroughs remain under ignored `docs/learning/`. Neither enters Git.

### Local validation incident

The parallel MS5 coverage installs encountered host disk exhaustion; the Docker builder
then reported overlay filesystem I/O errors and the existing local containers became
unhealthy. No test-pass claim is made for these attempts. Pruned regenerable uv cache
(1.5 GiB reported) and restarting Docker Desktop to recover its filesystem. Preserve all
volumes, model files, code and stash; restore the regular demo before proceeding.

### Coverage and local recovery completed

Docker recovered after restart; Web/API/demo-db/test-db are healthy and the local kind node
is Ready. Removed only reproducible uv/pip download caches (pip reported 3.24 GB removed).
All database volumes, model files and the stash were preserved. Reinstalled environments
partially created during disk exhaustion before trusting any test results.

Current coverage: API 94.74% (850 passed); collector 92.61% (9); processor 99.62% (27);
synthesizer 97.81% (24); Synthea 98.37% (6); ML workflow 99.11% (14); training 77.16%
(142, Linux); Python web gateway 99.11% (31). See the full
[uncovered-function inventory](docs/evidence/ms5-coverage-20261126.md).

Training's initial 68.86% exposed missing coverage of mirrored evidence/format modules.
Added behavioral tests for gap-aware arithmetic, immutable evidence, finite durations,
protected identifiers, exact unit requests and reconciliation provenance. Non-finite
durations are intentionally rejected before enrichment; tests assert that existing contract.
No production behavior or coverage exclusions were changed to pass.

Next: Kubernetes manifests and an idempotent synthetic initialization/deployment command;
validate locally before proposing a paid cloud deployment.

### Local Kubernetes application verified

Implemented `src/deployment/kubernetes/render.py` and `deploy_local.py`. Eleven boundary
tests and server-side resource validation pass. Database/migration, two API replicas and two
frontend replicas started; one real Step 32 synthetic question returned a complete generated
answer and two cards in 46.80 s (Mac Ollama, including loading). Repeated initialization
inserted zero rows and recognized all 231 duplicates. Scaled API 2 -> 3 -> 1 -> 2, checking
authenticated identity and PVC UID after each rollout. See
[local runtime evidence](docs/evidence/kubernetes-local-20261126.md).

Current local frontend: loopback port-forward 3001; original Compose demo remains on 3000.
This is not the required public cloud deployment. Next implement shared rate limiting for
replicas, bounded public synthetic sessions and network/TLS deployment policy, then prepare
the reviewed cloud/CD path. No new cloud costs have been authorized or incurred.


### Shared admission and public synthetic gateway

Added migration `0006` and `PostgresRateLimiter`: one bounded timestamp array per user,
row-level admission locking, database time read after the lock, and short transactions outside
inference. Kubernetes selects this backend explicitly; existing single-process installations
keep their memory limiter. Authentication still precedes admission, and storage failures return
the existing sanitized 503. Four new tests use the isolated PostgreSQL database: concurrent
replicas accept exactly the shared cap, restart cannot reset it, old events expire, users remain
independent, and HTTP rejection/failure occurs before model work. Full API suite: 854 passed,
94.81% line coverage.

Public gateway mode uses one explicit HTTPS origin and a server-owned synthetic credential.
The browser receives an intentionally public UI marker, never the upstream bearer token.
Only allowlisted read/question operations are forwarded, with synthetic mode and expected
account identity checked first. Local automatic connection remains loopback-only. Gateway
suite: 44 passed, 99.31% line coverage. Fourteen browser journeys pass after installing the missing pinned Chromium runtime.

Renderer adds optional default-deny network policies, frontend-to-API and API-to-database
permissions, and one explicit RFC1918 /32 model egress destination. Public rendering requires
this boundary. Seventeen renderer/bootstrap tests pass. NetworkPolicy packet enforcement
remains unverified: kind's default CNI is not evidence of enforcement. Cloud TLS/public routing
and a policy-capable CNI remain required before public use.


### Release recovery and ML validation implementation

`release.py` checks pinned cluster identity, synthetic mode and shared admission, migrates
before changing images, waits for rollouts, and requires an actual Step 32 answer. A local
nonexistent-image fault was observed and both previous images restored to 2/2 Ready; a
subsequent release passed real model QA (45.841 s, two cards). Schema downgrades are never
automatic. Nine release control-flow tests pass. Namespaced RBAC permits the intended rollout
watch while denying Secret reads and changes outside the synthetic namespace.

`cd.yml` only admits successful push CI runs for main in this repository, checks out that
exact SHA, publishes digest-addressed API/frontend images with a scoped build identity, then
releases with a separate scoped deploy identity. It is disabled until approved environment
configuration exists. actionlint v1.7.12 passes for CI/CD; there has been no cloud release.
CI now builds all eight application service images; the expanded matrix has not run remotely.

Added versioned reconciliation promotion thresholds and an output contract compatible with
`TransformerPredictor`. Validation-only ranking rejects smoke/unknown provenance, missing or
non-finite evidence, calibration failures, baseline/cohort regressions and incompatible
champion comparisons. Gate acceptance fixtures exercise byte integrity; actual tiny trained
models are separately observed to be rejected as smoke. Vertex compilation includes a CPU
promotion gate after comparison. Baseline validation scores are now emitted; full clean Git
SHA provenance replaces abbreviated `git describe` output. Comparison discovers windows using
structured arguments, without a generated shell command. Linux training suite: 162 passed,
78.01% coverage; ML workflow: 16 passed, 99.15%. New cloud training and end-to-end promotion
remain pending. The Step 32 Writer is not retrained by this reconciliation pipeline.

Repository tests: 85 passed. Public-content scan and diff checks pass in the unsynced working
clone. The Desktop/iCloud filesystem intermittently times out reading/materializing files;
owned changes are synchronized using sibling temporary files and atomic replacement, while
preserving the stash and ignored local artifacts. The original-tree scan must be retried
before handoff; no original-tree success is claimed for the timed-out attempt.

## 2026-11-26: approved cloud validation and artifact consumer

- User approved CLOUD_PLAN.md: two hours, $5 allowance, isolated GKE/L4/HTTPS; clean up new compute/network resources, retain course registry/identities. No Vertex training authorization.
- Latest ML workflow suite: 33 passed, 87.77% coverage; includes trigger decisions and artifact hash/provenance/tamper checks. Accepted artifact fixtures are illustrative and do not prove trained-model quality.
- Cloud preflight in progress; original three GPU VMs confirmed TERMINATED. No billable resource created yet.

## 2026-11-26: isolated GKE validation running

- Created the approved one-node `healthops-ms5-gke-1126a` cluster, separate VPC/subnet,
  10 GiB synthetic PVC, temporary HTTPS address and dedicated image registry. Original VMs
  remain stopped; no real records or personal infrastructure changed.
- Built and published AMD64 API/frontend images by content digest. This was a local validated
  source publication, not a GitHub Actions deployment run.
- Created course-only node/build/deploy/model identities and GitHub WIF restricted by numeric
  repository/owner IDs, main ref, workflow_run event and exact cd.yml workflow reference.
  Identity propagation initially rejected policy changes; verified permission and retry succeeded.
  No repository CD/ML enable variable changed and no service-account key created.
- L4 creation failed from stockout in central1 a/b/c (including retries); f lacks the machine
  type. A same-budget east4 substitution is proposed and awaiting user approval.
- Runtime DNS failure exposed a policy gap: GKE's node-local-dns Pod was not selected by the
  original kube-dns-only egress. Added both DNS Pod labels in kube-system, TCP/UDP 53 only;
  15 renderer tests pass. Initial migration failed, corrected policy applied, migration retried.
- Latest training suite: 162 passed, 78.03% coverage. Blog's aggregate latency figure rendered
  and visually checked; 712-word draft remains unpublished.

## 2026-11-26: cloud cleanup verified; ML serving boundary in progress

- Real GKE HTTPS browser: public synthetic connection, three metric cards, 403 cross-origin
  rejection, 404 unlisted upload, no browser storage credentials or JavaScript errors.
- Cloud question observed model_error because no L4 could be created. This is a verified
  unavailable-model UI, not a successful Writer answer. Cross-region substitution was declined.
- GKE API scaled 2 -> 3 -> 1 -> 2 with unchanged PVC/account identity. Scoped RBAC and a
  deliberately failed frontend rollout restored old images, with no database downgrade.
- Temporary cluster, all disks, load-balancer forwarding/proxy/map/backend resources, cert,
  address, subnet and network are now verified absent. Original three VMs remain TERMINATED.
  Course registry and keyless identities retained; no GitHub enable flag or production change.
- Latest API suite: 856 passed, 94.81%. Training suite after champion re-evaluation: 163 passed,
  78.18%. ML orchestration suite: 33 passed. Runtime fixture image built and loaded all three
  metrics through the real serving architecture; fixture weights are not accuracy evidence.
- Real non-smoke local CPU experiments on 120 and 1,000 synthetic users completed and were
  rejected by the unchanged quality gate. Source provenance is explicitly dirty. Full 5,000-user
  training is running in a bounded local container; kind was stopped temporarily to free memory
  and MUST be restarted afterward. The original Compose web demo remains separate.
- Implemented verified bundle consumer, incumbent re-evaluation, candidate image runtime check,
  immutable model init-image retention across code updates, and model/template rollback controls.
  The new release path has 13 control-flow tests; automatic workflow wiring and actual accepted
  candidate deployment remain unfinished. No new commits or pushes; original stash retained.

## 2026-11-26: full-data gate and automatic release wiring

- Full local 5,000-user / 298,986-day, 14-day-window Transformer run completed: fit 624.7 s.
  All numerical policy checks passed; the sole rejection was dirty Git provenance. No accepted
  bundle was manufactured or deployed. Previous small-data numerical rejections remain recorded.
- Restarted the temporary local kind cluster and loopback port-forward on 3001 after training.
  The original Compose frontend remains on 3000. Cloud teardown audit remains complete.
- Wired the disabled retrain workflow through incumbent snapshot, new-data re-evaluation,
  verified four-file download, runtime-validated API image, stale-source/champion checks,
  serialized release and post-rollout reconciliation plus Writer verification.
- Added boundary tests for wrong-cluster/personal metadata, incomplete or mutable model identity,
  bundle tampering/provenance, both model HTTP responses and compare-before-replace patching.
  Repository scripts: 111 passed. Gateway: 45 passed, 99.31% coverage. Actionlint passes all
  three workflows. Script/deployment lint and format checks pass after routine formatting fixes.
- Separate ML WIF provider, Vertex roles/budget and cloud release are not enabled or authorized.
  No new Git commits/pushes; final main CI/CD and accepted model deployment remain pending.

- Actual local Kubernetes fixture Pod completed init-image copy and non-root read-only model
  loading for all three metrics. No deployment or champion pointer changed; fixture evaluation
  remains explicitly rejected, so this proves the file-serving boundary rather than promotion.

## 2026-11-26: delivery draft and final build checks

- Latest `make web-demo` rebuilt and initialized successfully, preserved synthetic identity,
  and completed a real Step 32 answer with two cards in 47.983 s API time.
- Added the MS5 request/isolation/release architecture; all 371 then-current local Markdown
  links resolved. Updated the blog to 742 words including partial cloud results.
- Exported a 360.02 s, 1280x720 H.264/AAC local demo draft with actual browser/model interaction.
  Full decode and sampled-frame checks passed. Final human playback review, remote CI/cloud
  acceptance footage, final URL/QR and publication remain pending.
- Found a CI reporting failure: Writer-only coverage inherited the 70% gate but was 68.76%.
  Added offline worker tests for verified staging, failed subprocesses, tampered downloads,
  timeout termination and honest final receipts. Linux training suite now 167 passed, combined
  79.68%, Writer-only 71.03%. No threshold was relaxed.
- Seven service image builds passed. The eighth (ML workflow) and Compose integration rerun
  encountered host disk exhaustion; Docker's metadata write failed. Preserved all data volumes,
  removed only regenerable uv cache (2.8 GiB), and began Docker recovery before retrying.
- Desktop/iCloud reads still stall; original full content scan is not claimed. Public source
  is synchronized by atomic replacement. Original stash remains
  6dee23e2f3979188749eaae005ccb3a574fbfbe4 and its staged diff was empty when last checked.

## 2026-11-26: recovered runtime and Compose integration fix

- Cleared regenerable build cache (8.308 GB) and dangling images (2.4 GB), retaining all data
  volumes, models and named images. Docker recovered after restart; Compose and kind are healthy.
- All eight service images built; the workflow image also compiled its pipeline with its default
  no-cloud command. UV download caches are omitted from new API/workflow image layers.
- Compose initially exposed ten repository-layout failures. Test-only APP_DIR now preserves
  /workspace/src/api-service, with explicit read-only public-source/manifest mounts and the
  reconciliation extra. Retest: 850 passed, six documented optional/platform skips. No tests
  were removed or weakened. Swift package: 74 passed. Latest real demo rerun: complete Step 32
  answer, two cards, 46.850 s API processing.
- Fixed Make's container provenance: non-demo commands now pass a full Git SHA and flag both
  modified and untracked source. The fixture test checks tags do not replace commit identity.
- Final main-branch delivery and an accepted clean-source model release still need evidence;
  the six-minute draft explicitly labels these as pending.

## 2026-11-26: committed source and first green MS5 CI

- Committed reviewed public changes as 4f77d1f9f63b532122b4ebeb702f38f9cbb266f8 on
  codex/ms5-delivery and pushed that independent branch. GitHub Actions run 45902977466 passed
  all 17 jobs, including eight service images, coverage gates, API and browser integration.
  No cloud workflow was enabled. The original milestone4 branch/stash remain preserved.
- Began a fresh complete 5,000-user local CPU run from an exact frozen copy of committed training
  source. This supersedes neither the earlier dirty run nor its recorded rejection. A new gate
  result is required before accepting any artifact. kind is temporarily stopped again to free
  memory and MUST be restored after this run; the Compose demo on 3000 remains healthy.
- Added explicit file-URI support only for local kind release validation. Cloud promotion still
  requires immutable GCS bundle paths; local paths must identify the same verified ignored
  directory. Twenty-seven targeted release/identity tests pass; these changes are not included
  in the first green CI commit yet.

- Draft PR #2 targets main. Its actual pull_request CI run 45903434690 also passed; this is
  separate evidence from the push run. A concurrent-operator-change regression test confirms
  rollback reports the conflict and preserves the operator's Pod template instead of clobbering it.


## 2026-11-26: accepted local model, retention and rollback

- A new full-data CPU run from committed 4f77d1f passed the unchanged gate: accepted w14,
  22 epochs, 624.1 s fit, 5.1 s prediction. Its serving bundle and full incumbent re-evaluation
  both passed. Earlier dirty and small-data rejection outputs remain intact.
- Real immutable images were loaded into kind. Accepted candidate release verified reconciliation
  SHA/version/q50 and Step 32 QA (48.096 s, two cards). A code-only image retained the model
  (46.941 s). A bad Web image failed and restored both prior images; post-rollback QA passed
  with the same artifact (46.853 s). No cloud training or remote promotion is claimed.
- Fixed local verification after Pod replacement by opening a new ephemeral tunnel. Added a
  bounded retry for the read-only session handshake's transient 503; auth/model failures remain
  failures. First failed attempts are retained in local evidence. Repository tests: 119 passed.
- kind and Compose are available again on 3001 and 3000. Updated local learning notes and
  contribution evidence. Cloud GPU capacity, actual GitHub WIF/CD/Vertex execution, event URL/QR,
  final media publication and personal course forms remain pending.


## 2026-11-26: follow-up CI and delivery refresh

- Follow-up release changes were committed as 5f12a00. Push run 45905462986 and PR run
  45905469370 each passed all 17 jobs. Cloud CD/ML enable flags remain unset.
- README now describes the clean accepted local model, current test evidence, physical-device
  API configuration and the distinction between generated and fully verified explanations.
- Refreshed the six-minute video draft with accepted-model and green branch-CI evidence.
  Full decode, scene narration lengths and sampled visual inspection passed; MP4 SHA is
  4d817c0a0b5227c2f235308535db1a448a72f402f8459f9139271fc259099be8.
  The draft remains unpublished and explicitly labels missing cloud automation/event hosting.


## 2026-11-26: CPU training profile without new cloud resources

- The disabled retraining workflow now selects a fixed CPU or L4 profile before authentication.
  CPU is the default: locked CPU Torch, n1-standard-4, zero accelerators. Explicit l4 retains
  CUDA Torch and g2-standard-4. Image runtime and submitted hardware come from one profile.
- Full-data windows and quality policy are unchanged. This only affects reconciliation training,
  not the Step 32 Writer. No workflow variables, cloud resources or credentials were changed.
- Four offline tests verify CPU/L4 worker parameters, full-data defaults, invalid-profile refusal
  before output and safe append of GitHub step outputs. ML suite: 37 passed, 88.02% coverage.
  Local CPU evidence motivates the option; remote CPU timing/acceptance remain unverified.


## 2026-11-26: merged implementation and main CI

- Commit 566297e passed all 17 push and PR jobs. PR #2 was merged as
  c2e105a0566ac82a1283e0783437eea905e6058a after checking the exact head, mergeability,
  review state and disabled cloud flags. Main CI 45906616002 passed all 17 jobs.
  Main deployment 45906773734 and retraining 45906773747 were explicitly skipped, not passed.
- A read-only cloud audit found no temporary MS5 clusters and all three original GPU VMs still
  TERMINATED. No new resources were started. Both local demo health endpoints respond normally.
- The next cloud acceptance needs fresh approval for a bounded same-region session and CPU
  Vertex training; the previous session did not authorize this. A reviewable proposal remains
  local, and a permission question is pending. No region substitution is planned.
- Main CI is verified, but the goal is not complete: real cloud Writer/CD/automatic ML evidence,
  event-period URL/QR, final media publication and owner-provided forms are outstanding.


## 2026-11-26: corrected scheduling guarantee and bounded pipeline waiting

- Inspection of the locked Google component launcher showed STANDARD scheduling removes
  max_wait_duration. Removed the ineffective 600-second settings and corrected the queue-bound
  claim. A test executes the installed launcher with a fake client to verify this boundary.
- Added optional bounded submission-side polling, enabled at 5400 seconds in the still-disabled
  workflow. RPCs are bounded with retries disabled; transient observation failures re-poll the
  same job. Expiry requests cancellation of the exact submitted PipelineJob and fails the run.
- Cancellation is asynchronous/best-effort. Neither accepted cancellation nor runner timeout
  proves children are terminal or billing stopped; the cloud-session operator must verify both.
- ML suite: 50 passed, 89.38% coverage. Tests cover success after transient failures, terminal
  failures, deadline cancellation, cancellation denial, permanent observation errors, invalid
  deadlines and CLI wiring. All tests use fakes and a deterministic clock; no cloud calls ran.
- The pending new cloud budget request remains unanswered. No resource or identity changes were
  made, and the region restriction remains us-central1.


## 2026-11-26: approved follow-up stopped on regional GPU stockout

- The owner approved a second $5, two-hour session with a strict GPU-first prerequisite.
  Sequential g2-standard-4/L4 requests in us-central1-a, b and c all returned Compute
  ZONE_RESOURCE_POOL_EXHAUSTED_WITH_DETAILS. No VM or boot disk survived a failed attempt.
- Followed the approved stop condition: no GKE, HTTPS, Vertex CPU training, synthetic bucket,
  ML identity changes or workflow enable flags. No cross-region substitution was attempted.
- Removed the new IAP firewall, subnet and VPC; verified each resource absent. Cleanup finished
  at 00:11:13 UTC November 27 (19:11:13 Eastern November 26), and the deadline watcher exited.
  All three original GPU VMs remain TERMINATED. Retained course storage/identity configuration
  and the personal environment are unchanged. Private operation evidence is archived locally.
- Rechecked baseline main 6ea3f06: CI 45908174517 succeeded; repository cloud variables remain
  unset. Updated PLAN, evidence index and submission checklist without marking blocked runtime
  acceptance complete. See docs/evidence/cloud-capacity-20261126.md.


## 2026-11-26: continue non-cloud acceptance and prepare review assets

- Re-read the official MS5 rubric and added a requirement crosswalk separating course criteria,
  observed execution, project-specific choices and owner-controlled submission steps. L4,
  vLLM and Vertex are not mandated technologies; the GPU-first constraint belonged to the
  approved session, which remains closed. No new cloud resources or identity changes were made.
- Added `make delivery-check`: article-only word counting, local image checks, actual MP4
  container validation, full audio/video decode, dimensions, duration and SHA-256. A successful
  report explicitly excludes cloud verification, publication and course submission.
- The existing draft passes: 731 article words, one available figure, 360.02 s, 1280x720,
  decoded audio/video and unchanged MP4 hash. An unpublished review package is stored locally.
- Downloaded all eight report artifacts from green main CI 45915414222 (3350fcf). The XML
  training report loses package identity for same-named files; CI now also emits JSON coverage
  reports for exact source-path mapping. Coverage thresholds and tested modules are unchanged.
- Added failure-path asset tests. A renamed WebM fixture initially exposed filename matching
  in container detection; parsing now checks only FFmpeg's declared input format. Eleven new
  tests cover word boundaries, missing images/files, short/low-resolution/silent media, wrong
  containers, decode failures and successful reports that do not claim submission completion.

- Implementation acd3563 passed all 17 jobs in main CI 45916955684. Downloaded all eight JSON
  coverage artifacts and refreshed the public inventory using exact source paths and JUnit
  results. API main suite: 853 passed, three documented skips; parity with pandas passed in
  its separate CI step. All service coverage gates remain above 70%; model-training is 79.68%.
- The material check also ran successfully in the original Desktop workspace. The local review
  package contains only the article, referenced figure, MP4, hash report and explanatory README.
  No cloud deployment, publication, owner review or course submission is marked complete.


## 2026-11-26: automatic synthetic demo entry

- Removed the Account navigation/page and manual token form. Opening Overview or a direct
  Assistant link now establishes the synthetic session automatically. Reloading preserves the
  requested route and starts a new in-memory session; no credentials enter browser storage.
- Kept the existing gateway origin/identity checks and public-mode server-side credentials.
  Demo-unavailable/expired states disable data controls and offer an explicit retry, with no
  automatic replay of questions. Clear chat removes only tab-local conversation state.
- Verification: 17 browser tests against the isolated synthetic test API/DB, 45 gateway tests,
  five JavaScript tests, lint/format and public-content checks passed. Browser checks cover
  direct links/reload, initial failure/retry, unconfigured sessions, public mode and expiry.
- Rebuilt only the local Web container. Real unmocked Step 32 browser QA returned a complete
  generated answer and two evidence cards in 47.412 s. Three viewport widths (1440, 1280, 390)
  had no JavaScript errors or horizontal overflow. Recording instructions now reflect auto entry.
- Removed only the owner's explicitly approved unused local qwen3:14b model. Retained qwen3:8b,
  the verified Step 32 Writer and the embedding model; no database volume or stash was changed.

### Rolling synthetic browser history — 2026-11-26

- Replaced the fixed v1 history with deterministic v2: 30 days, 145 observations, independent
  provider noise and missing days. Each metric has source differences in both directions.
  Values keep the same relative-day shape when the entire calendar moves.
- Initialization upgraded the existing demo account without removing its database or credentials.
  API refresh is opt-in, synthetic-database-only, authenticated and scoped to generator-owned
  rows. Transaction locking prevents duplicate concurrent replacements; rollback preserves the
  previous window. Ordinary ingestion, real HealthKit data and DVC training data are unchanged.
- `/demo-config` verifies the configured synthetic identity before internal refresh. The browser
  polls while visible every 60 seconds and checks on entry/focus/navigation and before questions;
  rollover updates plots/suggestions and discards old conversation scope. No background job runs
  while the browser is closed; the next visit advances the window. Explicit `--end-date` remains
  available for fixed test windows.
- Local API suite: 861 passed, 1 optional skip; repository tests: 130 passed; gateway: 48 passed;
  browser: 18 passed; JavaScript: 5 passed. The new tests exercise cross-DST/year translation,
  provider divergence, atomic rollback, same-day no-op, concurrent refresh, identity gates and
  page rollover. Browser clock changes are mocked; database changes use real isolated PostgreSQL.
- `make web-demo` built and started the updated services and ran a real Qwen3-8B / Step 32 Writer
  question for 2026-11-20 through 2026-11-26: answered, complete, generated, 2 cards,
  45,961.060 ms API time. This is one integration observation, not a performance benchmark.
  The visible overview spans 2026-10-28 through 2026-11-26. Desktop 1440/1280 and mobile 390
  checks found no page errors or horizontal overflow. Evidence is local under
  `.local/frontend-review/rolling/` and `.local/web-demo/smoke.json`.
- Public-content, Python formatting/lint and JavaScript lint passed. Test-only PostgreSQL port
  exposure was removed after verification. No new cloud resources, Git publication or stash
  changes were needed. Kubernetes rendering is updated and locally tested, not deployed.

### Branch correction requested by the owner — 2026-11-26

- Preserve the completed committed implementation at 3971cc5 on `milestone4` and continue
  all development there, including Milestone 5. Keep the latest uncommitted UI/data changes local.
- Restore `main` file contents to 941dc00 (before the two agent-created MS5 merges) using
  revert commit `b335972`, retaining history. GitHub tree identity was verified against
  `941dc00`. No force push or history erasure.
- Remove the merged `codex/ms5-delivery` and `codex/ms5-pipeline-deadline` branches after
  verifying their commits remain reachable from `milestone4`. Preserve the original stash.
- Future `main` changes or new branches require a new explicit request; the milestone goal
  does not override this branch boundary.

### Chart interaction and local reconciliation restored — 2026-11-26

- Apple Health now uses solid blue and Google Health dashed orange. Pointer hover, keyboard
  focus and tap expose source/date/value while emphasizing every segment/point in that source;
  other sources fade. Escape/blur restores the plot; missing values remain gaps.
- Submitted clarification choices collapse into a closed scope summary; source changes,
  cancellation and new questions close obsolete controls. The next actual clarification is
  still interactive. Browser tests cover both successful continuation and discarded scope.
- The Demo previously omitted the reconciliation runtime/checkpoint. Compose now installs CPU
  inference and mounts the accepted bundle read-only. Startup checks gate/provenance/hash before
  running; no model bytes enter Git and no cloud VM is involved. The smoke checks an estimate
  from the pinned model in addition to the existing real Writer question.
- Router instructions explicitly preserve device reconciliation across metric/day replies to
  accuracy questions. No guard override was added; invented records and medical claims remain
  refused. Router metadata is versioned 2026-11-26.1; the iOS protocol fixture was updated.
- Real gateway replay: the screenshot question retained resting heart rate, asked only for a
  day, and answered the November 25 continuation in 24.18 s with a reconciliation card.
  Real Chromium replay clicking only Yesterday completed in 25.47 s, with generated Step 32
  prose, the evidence card and collapsed controls. Inference was not mocked. These are single
  observations, not latency benchmarks or proof of real-world device accuracy.
- Browser: 19 passed; gateway: 48 passed; JS: 5 passed; focused routing/reconciliation: 74
  passed and 1 optional skip; artifact consumer: 5 passed. A version-only iOS fixture mismatch
  in the initial full API run was corrected; fixture/iOS-contract checks then passed (16).
  The final full API rerun passed 861 tests (1 optional skip); repository tests passed 132.
  Desktop 1280 and mobile 390 previews had no page errors or horizontal overflow.
- Local evidence: `.local/frontend-review/interactions/` and
  `.local/frontend-review/reconciliation/`. Changes remain uncommitted on `milestone4`;
  `main` and the original stash are untouched. No production environment was changed.

### Eight-metric demo and native chart interaction — 2026-11-26

- V3 extends the rolling 30-day demo to 259 observations across all eight API metrics. New
  heart rate, HRV SDNN, active energy and exercise duration use HealthKit; HRV RMSSD uses
  Google Health. Current connector limitations are preserved; SDNN/RMSSD remain separate.
  Original steps/resting-heart-rate/sleep values are unchanged. Google point-metric daily
  summaries now use complete local-day boundaries, validated by the real daily-summary tool.
- V1/v2 manifests migrate without recreating accounts; generator-owned prior-version records
  are replaced atomically. Existing isolation, no-duplicate and concurrent refresh tests remain.
- Web Overview renders eight charts. Real daily-summary reads returned every metric with
  correct units/providers and no warnings. Desktop 1280 and mobile 390 checks found no page
  errors or horizontal overflow; evidence remains local in `.local/frontend-review/eight-metrics/`.
- Native Overview adds tap/drag/hover selection using ChartProxy coordinates and a tested
  two-axis nearest-point selector. Date/value stays concise, while screen-reader labels retain
  source identity. Blue solid Apple and orange dashed Google traces emphasize the selected
  source; clearing or loading another window resets selection. No ingestion/auth flow changed.
- Validation: 863 API tests passed, 1 optional skip; 19 browser, 48 gateway, 5 JS, 132 repository
  and 75 Swift tests passed. An unsigned iOS Simulator build succeeded. No physical-device
  gesture acceptance, personal data access or cloud deployment was performed.
- `make web-demo` upgraded the data and passed the real Step 32/reconciliation startup check
  (50,269.205 ms API time for its ordinary history question; one observation, not a benchmark).
  Native presentation and expanded synthetic data remain uncommitted on `milestone4`.

- Additional real-model check: a same-day question for SDNN and RMSSD returned answered/complete,
  generated Step 32 prose and separate evidence cards for both metrics in 44.31 seconds.

### Resumed MS5 technical acceptance — 2026-11-26

- Rechecked the official rubric and updated the requirement crosswalk. Deferred video, blog,
  presentation and personal submission tasks for this pass. Cloud real-model QA, actual
  GitHub deployment, automated retraining-to-release and final public hosting remain pending.
- Updated the existing isolated kind cluster to the current eight-metric working source.
  Reused its synthetic account and credential, upgraded generator-owned rows to v3 (259),
  enabled rolling dates, and retained the accepted reconciliation model and persistent volume.
  Code-only release used immutable image references and migration/readiness/real-model gates.
- Verified eight metrics, expected units/provider availability, no summary warnings, today's
  date window, preserved identity and exact reconciliation checkpoint hash. A real Step 32
  history question returned a complete generated answer with two cards in 51.378 seconds.
  Both API and frontend have two Ready replicas. Restored the local port-forward after rollout;
  kind is reachable on 3001 and the separate Compose demo remains healthy on 3000.
- Refetched CI 45926214354 artifacts for published milestone4 ec636cd: all 17 jobs successful,
  API coverage 94.85%, all seven backend services above 70%, Web gateway coverage 98.16%.
  Updated the exact-revision uncovered-function inventory. These artifacts do not represent
  CI coverage of the subsequent uncommitted eight-metric/native-chart changes.
- Read-only GitHub inspection confirmed main b335972 contains only repository-content.yml;
  CD/retraining workflows are on milestone4. Repository enable flags are unset/false.
  Environment-level variable inspection was unavailable, so no claim is made about those
  values. No repository settings, main, stash, credentials or paid resources were changed.
- Local runtime evidence: `.local/kubernetes/eight-metrics/`; downloaded exact-revision
  reports: `.local/final-coverage-ec636cd/`. Changes remain uncommitted on milestone4.

### Publication follow-up: window-loading race — 2026-11-26

- Published the eight-metric/native-chart increment as de4597a on milestone4. Its first CI
  run (45941654564) passed 16 jobs but exposed a browser timing race: changing the date window
  updated the heading before replacing the old charts, so an old expanded table could be
  clicked and then replaced during assertions. Earlier local runs had completed too quickly
  to reveal this stale-data interaction.
- `loadOverview` now removes the prior window's charts immediately and marks the region busy
  until the new results render. Identity reset clears the busy state. Existing chart request
  epochs still prevent late responses from overwriting a newer window.
- Added a browser regression that holds the steps response, verifies the new date heading
  has no stale interactive cards, then releases it and asserts all eight charts and the exact
  expected missing-value count. All 20 browser tests and five JavaScript tests passed locally;
  frontend lint/format also passed. No expected evidence or data assertions were relaxed.

## 2026-11-28: MS4 portable CPU entry

Implemented a default Docker CPU model service, pinned artifact downloader with segmented
SHA-256 verification/cache reuse, automatic synthetic initialization and a container-executed
real-model smoke. Retained the native/external developer entry separately. No cloud resources,
main changes, stash operations, commits or pushes were performed.

The prepared model release now targets the existing repository, following the owner's
preference. Publication and visibility changes remain unapproved. MS1-MS5 do not explicitly
require private repositories, but the course homepage prohibits sharing solutions before
submission; whether that includes this team-selected project needs TF clarification.
The repository remains private, so fresh-machine anonymous distribution is not yet complete.
Tests: 211 API boundary, 48 narrative, 134 repository/script and 53 gateway tests passed.
CPU model verification passed using a loopback-only local artifact mirror and empty
Docker model volumes: generated Step 32 answer, two cards, accepted reconciliation,
192.392 seconds API time. This does not establish public release availability.
See [CPU evidence](docs/evidence/ms4-cpu-bootstrap-20261128.md).

### CPU browser timeout correction

Fixed a missed frontend deadline: the browser still aborted at 155 seconds despite the
CPU gateway's 1260-second timeout. It now reads a bounded gateway-derived deadline.
The 200-second delayed-response browser regression passes, alongside all 21 browser,
55 gateway and 6 JavaScript tests. A real Chromium CPU question also passed in 182.978 seconds: complete answer, generated Step 32 Writer, two cards and no JavaScript errors.
Read-only remote inspection found 13 new milestone4 commits through `7c90039`; local
README and app.js edits merge cleanly in a three-way file preview. No merge/commit/push
was performed, and the existing stash and main remain untouched.

## 2026-11-28: Integrate the CPU entry with the latest milestone4

Committed the reviewed local changes and rebased them onto teammate revision `7c90039`.
Both the queued date-refresh fix and the gateway-derived browser deadline are retained.
No textual conflicts occurred. A Desktop filesystem index-write timeout interrupted the
original checkout rebase; its recovered tree was verified identical to the independent
local verification checkout before completing the rebase. Main and the original stash
were preserved. No cloud resource was started.

Post-rebase checks:

- API: 876 tests passed on the host, including pandas parity and native contract checks;
  coverage 94.77%. The freshly built Docker test image passed 870 tests with six skips for
  tooling unavailable in that image; the full host run covered those paths.
- Frontend: 55 gateway tests (98.19% coverage), six JavaScript tests and 21 Chromium tests.
  The delayed-answer test still waits after 200 simulated seconds and renders the response.
- Repository: 151 script/policy tests; Python lint/format, JavaScript lint, public-content
  checks, Compose validation and 141 local Markdown link targets passed.
- Data processor 27, synthesizer 38, collector nine, Synthea generator six and ML workflow
  50 tests passed, each above the 70% coverage gate. No cloud jobs were executed.
- Training: macOS aborted inside native LightGBM, including a single-thread retry.
  An existing Linux CPU test image ran the current source with networking disabled:
  167 tests passed, coverage 79.68%. An initial test mount omitted repository-relative
  contract paths (two failures); preserving the real layout fixed the harness without
  changing tests or application code. Linux CI remains the locked-install verification.

The CI container-build job now validates the CPU Compose overlay. Public model release
availability is still unverified and remains an explicit open acceptance item.

## 2026-11-29: Shared router and Step 32 vLLM configuration

The vLLM Web target now defaults both LLM backends to vLLM: Qwen3-8B for routing/tool
selection and the registered Step 32 LoRA for Writer/editor. Writer URL follows router
URL overrides. Preflight checks names and the default adapter's parent metadata; the
existing GPU-host checksum verifier remains required for actual weight identity.
The non-demo API has an opt-in `compose.vllm-client.yml` configuration for iOS or other
clients. No active app/database deployment was changed. The Ollama embedding URL now
inherits the chat URL only for an Ollama backend, avoiding invalid embedding calls to
vLLM; a separately configured embedding endpoint remains supported. Reconciliation stays
in its existing PyTorch service path.

The BF16 LoRA recipe retains its prior defaults while exposing context, sequence count
and memory-utilization settings for a later concurrent test. Missing host model directories
are no longer implicitly created. No quantized comparison is required for the next stage.

Verification: 880 API tests passed (94.78% coverage); Docker integration passed 874 with
six tooling-dependent skips covered by the host run. Combined vLLM protocol and repository
tests passed 174 cases. These include a mocked three-stage HTTP/timing path, actual Make
export evaluation without startup, rejection of missing adapter lineage, and synthetic
smoke responses that reject base-only Writer/fallback results. Both Compose defaults and
private endpoint overrides resolved correctly; a four-sequence override retained BF16.
Lint, format, public-content checks, local Markdown targets and whitespace checks passed.
The existing Web demo remains ready. No GPU server, VM, new cloud resource, commit or push
was started; a fresh authorized GPU run remains outstanding.

## 2026-11-29: Authorized GPU follow-up blocked by global quota

The $3, two-hour isolated validation was attempted for router plus Step 32 Writer and
concurrency two/four. All three us-central1 allocation attempts failed with global GPU
quota exhaustion (limit 1, usage 1), not a stockout. The active teammate GPU was not
modified. No VM or disk was created and no inference benchmark ran. New session network
resources were deleted and their absence verified; the cleanup watchdog exited.
The global quota check must precede networking in the next preflight. See
[the full outcome and remaining acceptance](docs/evidence/vllm-quota-20261129.md).

The Makefile and Compose definitions were inspected to explain all 17 target names and
the shared FastAPI implementation behind separate demo-api and api containers. No
application behavior changed. Model correctness and concurrency tests were not run
because GPU allocation failed; documentation/public-content checks cover only this report.

## 2026-11-29: Global GPU quota increase submitted

The owner authorized increasing global GPU quota from 1 to 2 at no request fee, then
resuming the same $3 isolated validation after approval. Cloud Quotas accepted the
request at 07:02:11 UTC: preferred 2, granted 1, reconciling true. No GPU was started.
The existing teammate workload and personal-data environment were not modified.
See [the request record](docs/evidence/vllm-quota-20261129.md). Actual approval and
updated router/Writer/concurrency verification remain outstanding.

At 07:02:17 UTC, Google denied the increase request without a detailed reason in the
API response. Actual global limit/usage remains 1/1; us-central1 L4 is 1/0. The request
is no longer pending. No duplicate request or GPU provisioning followed this denial.

## 2026-11-29: Shared vLLM GPU and bounded concurrency passed

Global GPU quota became available (1/0), so no new increase request was needed. An
authorized temporary L4 in us-central1-c loaded the pinned BF16 base and Step 32 LoRA
after central1-a/b stockouts. Both artifacts passed checksum verification. A real Web
gateway smoke passed with two cards and generated Writer text; reconciliation also
passed its preflight. Four independent synthetic-user warmups and 21 measured requests
passed. Median latency at concurrency 1/2/4 was 17.01/18.07/18.83 seconds. The vLLM
gauge observed 1/2/4 running requests, no sampled waits and zero preemptions. These
are small repeated-prompt results with prefix caching, not production throughput.

Added a bounded concurrent HTTP harness and tests: 11 unit checks passed, along with
Ruff and public-content checks. Raw evidence and credentials remain ignored. The GPU
is retained temporarily for the owner's manual browser review; cleanup remains open
and is scheduled for 20:03:03 UTC, with a separate two-hour VM automatic STOP.
See [configuration, results and limits](docs/evidence/vllm-concurrency-20261129.md).

## 2026-11-29: Manual-review tunnel recovery

The private SSH forwarding process exited during manual review while the L4 and vLLM
remained healthy. The helper had reused an administrative SSH control master with a
120-second idle persistence timeout. It now uses a dedicated connection with keepalives
and a session-bounded reconnect supervisor. The existing cleanup deadline remains intact.
Both reported synthetic questions reached the router after recovery: medical-advice
refusal and a reconciliation date clarification respectively. This was an external
connection failure, not evidence that the Writer failed on those questions.

The reconciliation clarification continuation also returned a complete generated Step
32 answer and one evidence card. A separate dedicated tunnel survived 150.09 seconds
without application traffic, then returned HTTP 200; that test tunnel was closed.
The owner-facing supervised connection and original cleanup watchdog remain active.

## 2026-11-29: RAG manual audit found missing dependencies and routing gaps

Twelve synthetic questions were checked on the running L4 session without changing the
app. Six of ten intended reference questions reached lookup_reference; two were refused
as out_of_scope, one valid English question as unsupported_language, and one failed router
interpretation. Both personal medical-advice controls were correctly refused. A Chinese
sleep-guideline question was incorrectly assigned English despite reaching reference.

The active demo has no embedding URL and zero reference chunks, so no retrieval succeeded.
The UI also conflates library-unavailable with no matching passage. These findings are
separate from the numerical-history concurrency pass and are now open plan items. See
[the audit and exact case categories](docs/evidence/rag-manual-audit-20261129.md).


## 2026-11-29: Synthetic Demo RAG connected and targeted routes repaired

Configured the independent native Ollama embedding endpoint while retaining vLLM chat serving.
Nine reviewed source hashes passed; 12 total sources yielded 570 chunks in the isolated Demo DB.
The new `make web-demo-rag` command guards its synthetic database target before connecting.
Unavailable embeddings, retrieval misses, and safety-screened content now have distinct messages.
The router recognizes guidelines/glossary/channel explanations while retaining medical refusals.
Unicode planner context and one bounded English-query repair support the tested Chinese questions.
Quotation truncation now counts its ellipsis inside the original character limit.

All ten original reference cases returned complete verified answers; both original medical
controls remained refused. Two paraphrases passed; three additional medical controls, a Spanish
request, and an injection control were refused. Actual browser reference/source-link checks passed.
The API/repository test selection passed 439 tests (2 skipped); Swift passed 75. No main/stash
changes, commits, pushes, personal-data access, new cloud resources, or budget/deadline extension.
See [the follow-up evidence and limitations](docs/evidence/rag-manual-audit-20261129.md).

A final numerical-history request also completed with generated Step 32 Writer text, confirming
that the RAG changes did not disconnect the existing history/narrative path.


## 2026-11-29: Owner review rejects current RAG answer quality

The owner completed manual GPU testing and requested early shutdown. Their warning-definition
example returned unrelated ECG passages and a full glossary. The previous 10/10 reference
checks prove execution and source quotation fidelity, not that the answers adequately address
the question. Product-quality acceptance is now explicitly open in PLAN.md. Code inspection
found an unrestricted dense candidate pool, a whole-glossary chunk, and direct multi-source
quotation rendering. Proposed follow-up focuses on app-specific knowledge, direct known-warning
resolution, scoped retrieval, concise answers, and relevance/usability regression criteria.
No corpus deletion, model replacement, or quality-fix implementation is claimed in this review.

Session 1129b cleanup was verified at 2026-11-29T20:00:24.657331+00:00: the temporary L4 VM,
boot disk, firewall, subnet and VPC are absent. Original VMs were not modified. The local
CPU Demo restoration returned success. No further GPU test is running or authorized by this
cleanup step; no new cloud resources were created.

## 2026-11-29: Focused definitions and scoped reference answers

Implemented the owner's approved refinement inside the existing knowledge tool. Exact tool
identifiers read authoritative Python definitions without embeddings/vector SQL. Other queries
use source allowlists before top-k, focused project sections, safety screening and short
contiguous excerpts. Reconciliation limitations now have their own project document. Reference
answers show evidence handles, with metadata/excerpts behind collapsed Sources in the browser.
No new Writer call or medical-advice capability was introduced.

Real local CPU questions for overlapping_intervals, reconciliation limitations and separate
channels completed with one relevant source each (277/350/280 characters); medication and
mixed diagnostic controls were refused. Initial model routing and tangential channel retrieval
failures were fixed and retested, not counted as successful quality checks. Five direct retrieval
paraphrases also stayed within the expected project scopes. API integration passed 905 tests
(6 skipped), reference/repository selection 180, browser 22, web gateway 55, JS 6, Swift 75.
See [focused-reference evidence and limits](docs/evidence/rag-focused-local-20261129.md).

No cloud resources, real-data changes, commits, pushes, main or stash operations. Owner review,
broader relevance evaluation and final Milestone 5 acceptance remain open.


## 2026-11-29: Project source access, Writer explanation and bubble sizing

The owner confirmed the revised reference answers were useful, then found that the new model
limitations link returned GitHub 404 because the document had not been published. Project cards
now open the current local knowledge index or running tool definitions through authenticated
`GET /v1/knowledge/project-source`. The endpoint only accepts allowlisted project paths; it
never reads arbitrary files, fetches URLs or redistributes third-party documents. External
reference links keep their existing behavior. This solves local preview without publishing.

Writer's `not_eligible` was intentional: the numerical evidence Writer packet rejects reference
cards. The backend now records `reference_extracts` and the UI explains direct quotation rather
than exposing an unexplained eligibility label. No Writer paraphrasing or medical-boundary change.
Short user bubbles now fit their content; long ones wrap within the existing maximum width.

The live synthetic CPU browser run completed a model-limitations question, displayed the explicit
Writer explanation and opened the indexed project document successfully. Browser checks passed
23 cases, including short/long bubbles, mobile overflow and source expansion. API tests cover
source authentication, exact project lookup, no URL/file fetching, and Writer bypass without an
extra model call. No GPU, real-data access, git commit or push.

Final API integration: 914 passed, 6 skipped. Web gateway: 55 passed; JS: 6 passed;
Ruff/format/ESLint and public-content checks passed. Existing main and stash are retained.

## 2026-12-03: replacement decided by the gate alone

The second held-out comparison on the previous version's test users (`healthops-holdout`,
plan criterion 9) is removed from the replacement plan, the tool, its entry point and its test.
`docs/model-replacement.md` now states nine criteria: 1 to 8 are the promotion policy enforced
by the gate on validation users, 9 is the API image build. `retrain.yml` gained a manual start
(`workflow_dispatch` on main with an optional registered data version, refused when not
registered; `pipeline/trigger.py` handles the `manual` summary) and carries the tested commit
through one job output for both start paths. Starting a retraining is the only manual step;
the gate's verdict decides the replacement and the `promote` job builds and rolls out. The
workflow stays disabled by repository variables and has not run in the cloud; it releases to
the Kubernetes deployment, while the Cloud Run service is still rebuilt from
`reconcile-model.json` by hand. Dated evidence files keep the comparison that was run by hand
for the current champion. ML workflow: 52 passed; training and promotion tests passed;
Ruff, link and public-content checks passed.
