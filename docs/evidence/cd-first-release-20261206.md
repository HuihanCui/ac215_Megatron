# First continuous-delivery release to GKE: 2026-12-06

`main` was set to the milestone5 code with merge commit `d098edb` (its tree is identical to
milestone5 at `4efe317`), which started the first run of the delivery workflow
([`cd.yml`](../../.github/workflows/cd.yml)) against the synthetic showcase: GKE cluster
`healthops-ms5-cd` (us-central1-a), public origin `https://8-232-168-238.sslip.io`. Synthetic
data only.

## Runs

| Run | Result |
| --- | --- |
| [CI 47690225698](https://github.com/HuihanCui/ac215_Megatron/actions/runs/47690225698), push to `main` | Passed |
| [CD 47690513632](https://github.com/HuihanCui/ac215_Megatron/actions/runs/47690513632), attempt 1 | `images` passed (1 min 39 s); `eval-gate` passed (8 min 53 s); `deploy` failed after 7 s at `get-gke-credentials`, before any change to the cluster |
| CD 47690513632, attempt 2 (re-run of the failed job) | `deploy` passed in 2 min 8 s, 120 s of it in the release step; it reused the passed gate and the built images |

The repository variables and the `ms5` environment (deployments from `main` only, no required
reviewer) were set by the repository owner before the run.

## The first deploy failure

`google-github-actions/get-gke-credentials` reported that the deploy identity lacked
`container.clusters.get` on `projects/ac215-project-509705/zones/us-central1-a/clusters/healthops-ms5-cd`.
The identity holds Kubernetes Engine Cluster Viewer under an IAM condition that limits it to
this one cluster, and the condition named the cluster as `.../locations/us-central1-a/...`.
IAM checks a zonal cluster under its `zones/` name, so the condition never matched. The
condition now lists both names of the same cluster, which keeps its scope; the in-cluster RBAC
from `access.py` was already in place. [VERTEX.md](../../src/deployment/kubernetes/VERTEX.md)
records the form to use.

## What the release changed

Deployments `demo-api` and `web-frontend` moved to revision 2 with 2/2 replicas ready each,
running `api@sha256:93cf9719…` and `web@sha256:a2028887…`: the digests Artifact Registry holds
for tag `d098edb…`. The release step reports success only after its own real-question check
through the gateway (synthetic identity, complete answer, generated Writer status, expected
Writer name, evidence cards) and the expected reconciliation artifact; otherwise
[`release.py`](../../src/deployment/kubernetes/release.py) restores the previous images.

## Independent checks after the release

- `/`, `/health/ready` and `/demo-config` at the public origin answered 200.
- Cloud Trace holds a `POST /v1/assistant/ask` trace at 19:34:55 UTC, the time of the release
  check, with nine spans: authentication, rate limit, journal intake, router, router queue,
  tool execution, execution queue and conversation save. Health probes were traced until the
  rollout and not after it, as the new code intends.
- MCP answers in header mode: an unauthenticated request gets 401 with
  `Bearer realm="HealthOps MCP"`, and the OAuth endpoints are absent. The API configuration
  still dates from the bootstrap, before MCP existed, and a release does not change it
  ([DELIVERY.md](../../src/deployment/kubernetes/DELIVERY.md#release-behavior)).

## Limits

- The gate's aggregate figures (pass rate, latency percentiles, paired test) are in the run's
  `ms5-eval-d098edb…` artifact and are not copied here.
- The release check's answer text was not inspected beyond the checks listed above.
- OAuth for hosted agents is not enabled on the GKE showcase; the classroom demo serves it.
