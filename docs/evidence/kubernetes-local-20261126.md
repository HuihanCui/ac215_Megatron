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

Remaining gates: distributed rate limiting, public synthetic-session handling, network
policies/TLS ingress, cloud infrastructure approval and execution, CI/CD deployment and
rollback, model-quality promotion automation, and final delivery artifacts. Scaling Ready
replicas is not evidence of increased model throughput or high availability across nodes.
