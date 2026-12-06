# Isolated GKE validation, 2026-11-26

This is an observed synthetic-only cloud session, not a completed final showcase. The user
approved two hours and a $5 allowance; a proposed cross-region GPU substitution was declined.
The original personal environments and all three original GPU VMs were left unchanged.

## Environment and source

- Project: `ac215-project-509705`; cluster `healthops-ms5-gke-1126a`, `us-central1-a`.
- One `e2-standard-2` node, GKE `1.36.4-gke.2377000`, Dataplane V2, kube-dns with NodeLocal
  DNSCache; isolated VPC, 30 GB node boot disk and a 10 GiB synthetic database PVC.
- Two API replicas, two frontend replicas, PostgreSQL/pgvector and migration Jobs.
- API image: `us-central1-docker.pkg.dev/ac215-project-509705/healthops-ms5-images/api@sha256:8bc1a7a718d884bdf1d2aa6f5b79e3e42fe905c3f5bdeed04da3b045f356acf6`.
- Frontend image: `us-central1-docker.pkg.dev/ac215-project-509705/healthops-ms5-images/web@sha256:128e0217e24da67537f226eba4fb9cff4ecf91b8e57c0e435a759ce650a5827c`.
- Images were built locally from the uncommitted MS5 working tree after local tests. They
  were not published by a GitHub Actions run and are not a tested main-branch release.
- Managed certificate became active; verified HTTPS host was `136-68-240-223.sslip.io`.
  This temporary host is removed during cleanup and must not become the event QR code.

## Observed application and policy checks

The initializer inserted 231 synthetic records. A real Chromium browser, without HTTP mocks
or disabled TLS verification, connected using the public synthetic session, loaded all three
metric cards and expanded daily values. No manual token entry, browser-storage credential or
JavaScript error occurred. The public marker is not the underlying API credential. A different
Origin was rejected with 403; a non-allowlisted upload route was rejected.

![Cloud synthetic overview](../delivery/assets/cloud-overview-20261126.png)

Actual TCP tests from the running application Pods established:

| Connection | Observed outcome |
| --- | --- |
| API -> database:5432 | Connected |
| Frontend -> API:8000 | Connected |
| Frontend -> database:5432 | Timed out at 3 seconds |
| API -> arbitrary public HTTPS address | Timed out at 3 seconds |

The first migration exposed a real DNS policy gap: only kube-dns Pods were allowed, while
GKE resolved through a node-local-dns Pod. After allowing both DNS Pod labels in kube-system
on TCP/UDP 53, a new migration Job completed in nine seconds. Other egress remained denied.
A regression test checks this bounded DNS exception.

## Scaling and rollback

Commands, using the dedicated kubeconfig/context and `healthops-demo` namespace:

```sh
kubectl scale deployment/demo-api --replicas=3
kubectl rollout status deployment/demo-api
kubectl scale deployment/demo-api --replicas=1
kubectl rollout status deployment/demo-api
kubectl scale deployment/demo-api --replicas=2
kubectl rollout status deployment/demo-api
```

Observed ready counts were 3, 1 and 2; the database PVC UID and synthetic account Secret UID
remained unchanged. This demonstrates manual replica scaling, not multi-node high availability
or an automatic throughput improvement.

A release deliberately selected a nonexistent frontend digest. Migration completed, the
frontend rollout timed out, and `release.py` restored both previous application images, with
no rollback failure and no schema downgrade. The old frontend replicas remained available.
Kubernetes admin impersonation exercised the scoped deploy identity: patching the named API
Deployment was allowed; reading Secrets and patching default-namespace Deployments were denied.
This is observed RBAC behavior, not proof of a GitHub OIDC token exchange.

## Identity configuration and missing model evidence

Dedicated build/deploy/node/model identities and a GitHub Workload Identity Federation provider
were created without keys. The provider restricts numeric repository and owner IDs, main ref,
workflow_run event and the exact cd.yml workflow reference. Build permissions are repository
scoped; deploy cluster lookup and namespace RBAC target only the course cluster. New identity
permissions initially needed propagation before bindings succeeded. No CI/CD enable variable
was changed; a merge-triggered delivery still needs verification.

L4 creation returned stockouts in us-central1-a/b/c, including retries; us-central1-f does not
offer the requested type. No GPU VM was successfully created. The user declined changing
regions. The model endpoint consequently remained unavailable. A browser question returned
`status: model_error` and the explicit unavailable message, with request timing and no browser
error. The initial expectation of a clarification was incorrect because routing also calls
the model; that check was recorded as failed and the unavailable behavior was then tested
explicitly. **No cloud Writer answer or successful full release is claimed.**

![Observed unavailable model state](../delivery/assets/cloud-model-unavailable-20261126.png)

## Cleanup and limitations

Cleanup finished at 2026-11-26T21:32:28Z. Direct cloud API checks confirmed absence of
the cluster, node boot disk, synthetic PVC disk, both forwarding rules, both target proxies,
URL maps, backend services, managed certificate, static address, subnet and isolated VPC.
All failed GPU attempts left no VM or GPU boot disk. The original three GPU VMs remain
TERMINATED. The temporary HTTPS URL no longer serves this application. Course images and
identity metadata are retained as authorized; their small storage costs remain. The $5 value
is an allowance, not a cloud billing cap or observed invoice.

Private command logs, resource ledger, screenshots' browser assertions, scaling observations
and rollback JSON remain under `.local/kubernetes-cloud/`. They are not committed. Final
showcase availability, real-model cloud QA, WIF execution and a successful main-triggered
release remain unverified.
