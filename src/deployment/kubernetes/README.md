# Isolated Kubernetes application

This directory renders the synthetic course application. It is deployment tooling, not a new
application service. The regular Compose demo and personal iOS/cloud environment are separate.

The current Gemini deployment uses the [Vertex GKE runbook](VERTEX.md).

## Historical self-hosted verification

Eleven renderer/bootstrap tests and server-side validation pass on kind v0.33.0 / Kubernetes
v1.37.0. Application startup, one real Step 32 question, idempotent redeployment and API scaling
2 -> 3 -> 1 -> 2 passed. See [the observed local evidence](../../../docs/evidence/kubernetes-local-20261126.md).
A separate temporary GKE run verified HTTPS, network isolation and manual scaling, then was
cleaned up. Real cloud Writer QA, an active final public URL and automatic GitHub delivery
remain unverified. The local run does not establish distributed model throughput.

`render.py` emits native Kubernetes JSON, which `kubectl` accepts like YAML. It separates
storage, migration, API and frontend phases so database migration finishes before API rollout,
and synthetic account initialization finishes before frontend rollout. Secrets are references;
credentials never appear in rendered configuration or command arguments. Cloud application
images require digests; `--local` explicitly permits local image tags for kind.

## Local run

Prerequisites: Docker, kind, kubectl, uv, and the verified local Ollama base/Step 32 models
prepared by `make web-demo`. The model endpoint must be reachable from the cluster's Pods.
Use a dedicated kubeconfig rather than changing the user's existing cluster context.

```sh
# From the repository root; binaries can be installed in the ignored .local/bin directory.
mkdir -p .local/kubernetes
kind create cluster --name healthops-ms5 --kubeconfig .local/kubernetes/config --wait 120s

docker build -t healthops-ms5-api:local src/api-service
docker build -t healthops-ms5-web:local src/web-frontend
kind load docker-image --name healthops-ms5 healthops-ms5-api:local healthops-ms5-web:local

python3 src/deployment/kubernetes/deploy_local.py \
  --kubectl .local/bin/kubectl --kubeconfig .local/kubernetes/config

kubectl --kubeconfig .local/kubernetes/config --context kind-healthops-ms5 \
  -n healthops-demo port-forward service/web-frontend 3001:3000 --address=127.0.0.1
```

The deployment command is restricted to `kind-healthops-ms5` and namespace `healthops-demo`.
It refuses an existing namespace without the synthetic label, preserves database passwords,
uses loopback-only temporary port forwards to run the existing initializer, and publishes its
rolling-date manifest and synthetic account token into a namespaced Secret. Local credential
copies must stay under `.local/`. Frontend replicas mount that Secret read-only, so they do not
share a single-node writable filesystem. With `HEALTHOPS_DEMO_ROLLING_DATES=true`, the gateway
refreshes the generator-owned 30-day window through the authenticated API and reads the current
dates from that response; it does not write the Secret mount. PostgreSQL retains its own volume.

Existing fixed-date deployments need the operator initializer rerun with the saved synthetic
credentials and without `--end-date`, followed by updating `demo-state` and enabling the rolling
ConfigMap setting. A code-only `release.py` intentionally updates images while retaining the
accepted reconciliation model; it does not replace ConfigMaps or reinitialize data. Do not
rerun a baseline deployment over a promoted model without reviewing its Pod template.

An initialization or migration failure stops the command before frontend rollout. The regular
demo is not reconfigured. A successful bootstrap is not proof of real-model QA: verify a full
answer with `narrative_status=generated`, expected model identity and evidence cards separately.

## Scaling and remaining gates

API and frontend are Deployments; PostgreSQL is a single StatefulSet. Readiness checks database
connectivity/schema on the API; API liveness uses its independent `/health/live` endpoint.
Pods run without root, privilege escalation, writable root filesystems or service-account tokens.
The only exposed services are ClusterIP; local access requires a loopback port-forward.

Manual scale commands, once the application has been verified:

```sh
kubectl --kubeconfig .local/kubernetes/config --context kind-healthops-ms5 \
  -n healthops-demo scale deployment/demo-api --replicas=3
kubectl --kubeconfig .local/kubernetes/config --context kind-healthops-ms5 \
  -n healthops-demo rollout status deployment/demo-api
kubectl --kubeconfig .local/kubernetes/config --context kind-healthops-ms5 \
  -n healthops-demo scale deployment/demo-api --replicas=1
```

## Public mode and network boundaries

Kubernetes selects `HEALTHOPS_ASSISTANT_RATE_LIMIT_BACKEND=postgres`. Migration 0006 stores
one bounded sliding-minute timestamp array per authenticated user. PostgreSQL row locks
serialize admission across replicas. Scaling or restarting API Pods does not reset the quota;
database failures fail closed with 503. Inference never holds the admission transaction open.
The default quota is 10 questions/minute for the shared synthetic account, not 10 per visitor.

Rendering with `--public-origin https://demo.example` disables local token handoff and enables
the synthetic public gateway. The browser receives a public session marker; the API credential
stays in the read-only Secret. Every proxied call checks synthetic data mode and the configured
account ID. Uploads, account creation, connector OAuth and arbitrary API paths are unavailable.
Public access is intentionally anonymous; the marker is not authentication or per-visitor identity.

Public rendering also requires `--model-egress-cidr 10.10.0.5/32` and a matching literal model
origin such as `--model-url http://10.10.0.5:11434`. The renderer emits default-deny policies and
permits only frontend ingress, frontend -> API, API/migration -> PostgreSQL, API -> that model
IP/port, and DNS to kube-dns/node-local-dns in kube-system. Apply the network phase before making a public
frontend reachable. No database, API or model service is publicly exposed by these manifests.

Enforcement requires a capable CNI (verified: GKE Dataplane V2). kind's default CNI accepting
these resources does **not** prove network isolation. The DNS rule selects kube-dns and node-local-dns Pods;
other DNS configurations require an explicitly reviewed destination. Verify allowed and
denied connections in the target cluster, including the cloud load balancer health checks.
See [Kubernetes NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/).

The approved temporary GKE session verified HTTPS, policy enforcement, digest-based image
publication, scoped release permissions and failed-rollout recovery, then deleted its compute
and network resources. Real cloud Writer QA was blocked by regional L4 stockout; GitHub WIF
execution and successful automatic delivery remain pending. See
[cloud evidence](../../../docs/evidence/kubernetes-gcp-20261126.md).
Local replica success is not a claim of production high availability or public deployment.

### DNS with GKE Dataplane V2

GKE enables NodeLocal DNSCache on current releases. The network policies allow DNS only to
`kube-dns` and `node-local-dns` Pods in `kube-system`, on TCP/UDP 53. Allowing only the
former failed database-name resolution during the first cloud migration attempt. This
exception does not allow general egress to the system namespace. See Google's
[NodeLocal DNSCache documentation](https://cloud.google.com/kubernetes-engine/docs/how-to/nodelocal-dns-cache).
