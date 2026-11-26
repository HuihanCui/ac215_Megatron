# Local MS5 release and validation-gate increment — 2026-11-26

Source baseline: `a3727eaea668691d691c4c99ef125073efd32751` plus uncommitted MS5 changes.
No new GitHub Actions or cloud success is claimed. Preserve this distinction when collecting
final evidence against a committed revision.

## Shared admission and browser boundary

- Full API suite: 854 passed, 94.81% line coverage. Four new PostgreSQL tests cover concurrent
  shared admission, restart persistence, window expiration/user isolation and HTTP failure paths.
  Twenty-four requests across four limiter instances with a cap of three admitted exactly three.
- Python gateway: 44 passed, 99.31% coverage. Public mode sends only a public UI marker to the
  browser, checks explicit Host/Origin and synthetic account identity, and blocks upload routes.
- Chromium: 14 passed after installing its missing pinned runtime. The main journey traverses
  real HTTP and the isolated PostgreSQL database with a scripted LLM. The public-mode UI test
  separately mocks the mode/session boundary; it is not a public TLS or real-model test.
- JavaScript lint and five domain tests pass. Empty values, observed zero and missing days
  remain different states; source/conversation correction behavior stays covered.

## Kubernetes release recovery

Updated local images:

- API `healthops-ms5-api:limits-v1`: image ID
  `sha256:d648fc573edac90edb12508ec5d1e3979a44b242949a78be606bcbd0cd55d7ef`.
- Frontend `healthops-ms5-web:public-v1`: image ID
  `sha256:c142f99dbac3661aaa11260225eb758600f3a055811bbeed1a54c699fc2c141f`.

Repeated synthetic initialization inserted zero records and recognized all 231 duplicates.
A real Step 32 question after this rollout returned the expected +1 bpm statement and two
cards in 45.612 s. This is an end-to-end functional observation, not a latency benchmark.

Release `rollback-probe-1` deliberately requested an absent frontend tag. Readiness failed;
`release.py` restored both captured previous image references, and both Deployments returned
to 2/2 Ready. No schema downgrade occurred. Release `verified-release-1` then completed a real
Writer question in 45.841 s with two cards.

The namespaced release role was applied to an artificial local Kubernetes User identity.
It could watch the named API Deployment; Secret reads and Deployment changes in `default`
were denied. The complete release was then rerun under that identity using Kubernetes
impersonation: `rbac-verified-1` succeeded and verified a real Writer answer in 46.272 s.
This proves the local RBAC path, not Google Workload Identity Federation authentication.

Nine isolated release control-flow tests cover migration-first order, migration failure,
rollout/question failure rollback, cluster identity and redirect/origin rejection. Raw local
reports are under `.local/kubernetes/`; no bearer token is written to release reports.

## ML validation gate

The Linux training suite passed 162 tests at 78.01% coverage before the subsequent timestamp
validation refinement. It includes controlled acceptance/rejection fixtures and a real tiny
synthetic prepare -> two-window training -> comparison -> **smoke rejection** exercise.
The fixtures' accepted scores are illustrative, not observed production model quality.

The gate policy binds finite validation scores, subgroup counts, calibration, missing-data
rules, baseline/champion comparisons, synthetic data provenance and artifact hashes. It writes
an accepted completion report last; deployment must additionally verify/load the actual weights.
Test-set scores do not choose the promoted window.

The compiled Vertex graph now includes a CPU validation gate after comparison. W&B-disabled
compilation omits the secret from worker environments. The ML workflow has a real Dockerfile
whose default command only compiles the graph; no cloud submission occurs by default.

## Remaining limits

Cloud TLS/network-policy enforcement, federation setup, expanded CI container-build matrix,
automated retraining triggers and an accepted trained-model deployment remain unverified.
The deployment workflow is disabled until explicit approval and setup. No original real-data
services, credentials or stopped VMs were modified. The repository stash remains preserved.
