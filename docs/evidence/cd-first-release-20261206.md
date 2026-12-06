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
- MCP answered in header mode: an unauthenticated request got 401 with
  `Bearer realm="HealthOps MCP"`, and the OAuth endpoints were absent. The API configuration
  dated from the bootstrap, before MCP existed, and a release does not change it
  ([DELIVERY.md](../../src/deployment/kubernetes/DELIVERY.md#release-behavior)).

## OAuth enabled after the release

An operator added `HEALTHOPS_MCP_PUBLIC_URL=https://8-232-168-238.sslip.io` to
`demo-api-config` (14 keys to 15, the value the renderer writes at bootstrap) and restarted
`demo-api`; revision 3 was ready on both replicas after 40 s. Removing the key and restarting
again returns to header mode. Checks through the public origin with a synthetic OAuth client:

| Check | Result |
| --- | --- |
| Unauthenticated `POST /mcp` | 401 with `resource_metadata`; the protected-resource document names `https://8-232-168-238.sslip.io/mcp` and this origin as its authorization server |
| Registration, consent, PKCE token exchange | Token issued |
| 2026-07-28 `server/discover` with `Mcp-Method` | 200, `tools.listChanged: false` |
| Official client pinned to 2026-07-28 | 11 tools including `ask_healthops` (not called); `daily_summary` answered; a workout logged, read back and deleted |
| Handshake-era client | negotiated 2025-11-25, 11 tools |
| `GET /mcp` | 405 with `Allow: POST` in 0.11 s |
| Cloud Trace | 19 traces for the session: `/register`, `/authorize`, `/oauth/consent`, `/token`, and one `POST /mcp` per MCP request; each tool call carries one stage span (`mcp_daily_summary`, request 45 ms; `mcp_log_journal_entries`, 31 ms; `mcp_read_journal_day`, twice; `mcp_delete_journal_entry`) |

## Limits

- The gate's aggregate figures (pass rate, latency percentiles, paired test) are in the run's
  `ms5-eval-d098edb…` artifact and are not copied here.
- The release check's answer text was not inspected beyond the checks listed above.
- On the GKE showcase `ask_healthops` is offered to OAuth clients and calls Gemini, limited to
  10 questions a minute per connection like the public page; the classroom demo removes it.
