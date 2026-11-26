# Milestone 5 runtime and release architecture

This document describes implemented boundaries. The [evidence index](evidence/README.md)
identifies which paths ran locally, in the temporary GKE session, or only in controlled tests.
The temporary cloud resources have been deleted; there is no final showcase URL yet.

## Request path

```mermaid
flowchart LR
    Browser[Browser: synthetic course demo] --> Gateway[FastAPI web gateway]
    Gateway --> API[FastAPI API replicas]
    API --> DB[(Synthetic PostgreSQL)]
    API --> Router[Qwen3 router]
    API --> Writer[Step 32 Writer]
    API --> Reconcile[CPU reconciliation model]
    Router --> Evidence[Scoped tools and evidence checks]
    Evidence --> Writer
    Personal[iOS personal-development entry point] --> Separate[Separate personal API and database]
```

The browser talks only to the same-origin gateway in `src/web-frontend/web/main.py`.
In public mode, a public session marker selects the server-held synthetic credential; it does
not authenticate an individual visitor. Every request checks the expected account and synthetic
mode. Only listed read/question operations are proxied. Uploads, account creation and connector
OAuth are unavailable through this public gateway. Browser storage contains no account token.
Local mode can hand off an initialized synthetic token only from a loopback origin.

API replicas share PostgreSQL admission state through `assistant/limits.py` and migration 0006.
The account has one sliding-window allowance across replicas; a database error fails closed.
An inference call does not hold the admission transaction open. Deterministic tools compute
statistics and build evidence; the Writer explains those outputs, with final checks rejecting
unsupported claims. Timing covers gateway, admission, routing, tools and Writer work; available
inference-server timings remain distinct from application round-trip duration.

The shared model adapters support Ollama and optional vLLM for either Web or iOS callers.
The tested deployment defaults to Ollama Q4 because the observed serial L4 comparison favored
that configuration. It did not establish framework-only performance or concurrent throughput.
The personal iOS environment is separate from all course initialization, tests and deployments.

## Kubernetes resources and isolation

`src/deployment/kubernetes/render.py` renders API/Web Deployments, database StatefulSet/PVC,
ClusterIP services, configuration, probes, non-root containers and bounded resources. Bootstrap
runs additive migrations and the idempotent synthetic initializer before frontend rollout.
Account credentials are mounted read-only from a namespace Secret; repeated initialization
preserves identity and dates. Database values are never copied into image layers or Git.

Public deployment adds managed HTTPS and default-deny policies. Allowed traffic is frontend
inbound, gateway-to-API, API/migration-to-database, API-to-the-configured private model IP/port,
and DNS to kube-dns/node-local-dns in kube-system. Real GKE tests checked permitted and denied
connections, HTTPS and replica scaling. Model ingress/real cloud answers remained unverified
because no approved-region L4 was available. PostgreSQL is a single StatefulSet, not a highly
available database cluster; replica scaling does not prove production availability.

## Application and model delivery

```mermaid
flowchart TD
    Change[Main push: source or registered synthetic data] --> CI[CI: lint, unit, HTTP/browser tests, coverage, image builds]
    CI --> CD[Application CD: tested SHA and immutable images]
    CI --> Relevant[Reconciliation change detector]
    Relevant --> Snapshot[Snapshot active model SHA and bundle]
    Snapshot --> Prepare[Prepare synthetic data and user split]
    Prepare --> Train[Train context windows]
    Train --> Compare[Report results and evaluate validation-only gate]
    Compare --> Reject[Rejected: report only, no deployment]
    Compare --> Accepted[Accepted: four checksum-bound files]
    Accepted --> Build[Verify bundle and load it in API image build]
    Build --> Release[Check main and incumbent still match]
    CD --> Release
    Release --> Verify[Migration, rollout, real Writer and model identity checks]
    Verify --> Success[Successful release]
    Verify --> Rollback[Restore old images and model template]
```

`.github/workflows/cd.yml` and `retrain.yml` are disabled until the approved repository settings
and cloud prerequisites are ready. They require a successful main push CI run from the same
repository, use the tested SHA, reject stale source, and share a release concurrency group.
Build and deployment use separate keyless identities. The configured course federation trusts
only CD; retraining requires separate federation, permissions and budget approval.

The reconciliation gate uses validation users and unchanged versioned thresholds for baseline
regression, subgroup errors, interval calibration and missing-data behavior. It re-evaluates
an incumbent on the new validation data. Test scores are reporting-only. A complete accepted
bundle binds code, dataset, split, policy, metadata and weight identities. The Step 32 Writer
is independently pinned and is not retrained by this workflow.

`model_release.py` retains the accepted API image as an init container which copies the model
into a per-Pod volume. The API mounts it read-only. Ordinary code updates retain that init image.
`release.py` uses a compare-before-replace patch, checks the expected incumbent, and verifies
both the served reconciliation identity and a complete synthetic Writer answer. Failure restores
the previous images/model template. Migrations are not downgraded, so schema changes must remain
compatible with the previous application release.

The first full local 5,000-user experiment was rejected for dirty-source provenance. A fresh
run from committed source passed the unchanged gate and deployed into local kind. Real
reconciliation identity checks and complete Writer questions verified the accepted release,
code-only model retention and recovery after a failed image. See the [observed evidence](evidence/reconciliation-local-20261126.md).
Automatic cloud training and delivery remain unfinished acceptance criteria.
