# Local Kubernetes acceptance — 2026-11-26

Observed on kind v0.33.0, Kubernetes v1.37.0, Docker Desktop on Apple Silicon. The cluster
and kubeconfig are isolated from existing cloud environments. No GCP cluster was created.

| Check | Observed result |
| --- | --- |
| Server-side validation | Namespace, ConfigMap, Services, StatefulSet, migration Job and Deployments accepted |
| Database | One Ready PostgreSQL Pod; 10 GiB ReadWriteOnce PVC Bound |
| Application startup | Two Ready API Pods and two Ready frontend Pods |
| Initial synthetic ingestion | 231 received, 231 inserted, zero duplicates |
| Repeat deployment | 231 received, zero inserted, 231 duplicates; same identity |
| Real question | Complete answer, generated Step 32 narrative, two evidence cards |
| Manual API scaling | 2 -> 3 -> 1 -> 2; rollout completed at every step |
| Availability during scale checks | Three authenticated identity requests after each rollout succeeded |
| Persistence | Synthetic identity and database PVC UID unchanged across scale checks |
| Local policy tests | 11 renderer/bootstrap tests passed |

The real question asked for resting-heart-rate change from November 19 to November 25, 2026.
The response reported a 1 bpm increase and returned both synthetic source cards. End-to-end
latency was 46.80 s, including local model loading. Inference used native Mac Ollama and the
verified `healthops-writer-focused16-step32:q4_K_M` Writer, not the deleted L4 VM. This is an
acceptance observation, not a repeatable performance benchmark.

The running frontend is available through a loopback port-forward on port 3001. The existing
Compose demo on port 3000 remains separate. The course's public cloud URL requirement is
**not** satisfied by this local run.

Commands are documented in [the Kubernetes guide](../../src/deployment/kubernetes/README.md).
Scaling used `kubectl scale deployment/demo-api --replicas=3`, then 1, then 2, each followed
by `kubectl rollout status`, in the explicit `kind-healthops-ms5` context and `healthops-demo`
namespace. Raw deployment, smoke and scaling evidence stays under ignored `.local/kubernetes/`.

Tests validate rejection of floating cloud image tags, credential-bearing model URLs,
non-synthetic namespaces and public credential output paths. They also check Pod privileges,
private service exposure, persistent storage, probe separation and secret-safe error handling.
These are narrower than a security audit or cloud deployment verification.

The table above records the initial fixed-window bootstrap. Later evidence verifies shared
PostgreSQL admission, public synthetic-session handling, local model promotion/rollback and
temporary GKE TLS/network/scaling; see [GKE evidence](kubernetes-gcp-20261126.md) and
[model release evidence](reconciliation-local-20261126.md). Still unobserved: complete real
cloud Writer QA, GitHub-triggered cloud deployment and automated training-to-release execution.
Scaling Ready replicas does not establish increased model throughput or multi-node availability.

## Resumed eight-metric application acceptance

The existing isolated kind cluster was upgraded from fixed v1 data to rolling v3 data using
milestone4 ec636cd plus the uncommitted eight-metric/native-chart increment. This is an observed
local working-source run, not a published CI revision or a new model-training provenance claim.

- The initializer replaced only generator-owned synthetic records: 259 received and inserted.
  The saved account identity and credential remained identical; the existing PVC was retained.
- All eight daily-summary metrics returned their expected units and provider sets, with no
  warnings. The manifest spans October 28 through November 26, 2026 and enables rolling dates.
  HealthKit SDNN and Google Health RMSSD remain separate metrics; unsupported source/metric
  combinations are not fabricated.
- The read-only Secret manifest is refreshed through the API response, with
  `HEALTHOPS_DEMO_ROLLING_DATES=true`. The actual current-date refresh passed. Future midnight
  behavior is covered by clock-controlled unit tests, not an observed overnight cluster run.
- `release.py` ran migrations, deployed digest-addressed application images and retained the
  accepted reconciliation checkpoint `aa0ade6eaac5c5c8f03a235268442afa66f38e90a630782517727e6c655c5fef`.
  The real reconciliation endpoint returned an estimate from that exact checkpoint.
- A real resting-heart-rate history question returned answered/complete status, generated
  Step 32 prose and two evidence cards in 51.378 seconds. Native Mac Ollama supplied inference;
  no VM was started. This single observation is not a performance comparison.

Raw reports and build logs stay under `.local/kubernetes/eight-metrics/` and
`.local/kubernetes/eight-*.log`. No tokens or raw account records are published. Existing
cloud/automation acceptance gaps remain unchanged by this local verification.
