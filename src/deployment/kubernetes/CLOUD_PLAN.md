# Proposed isolated GCP validation session

Status: the approved November 26 session is complete and its temporary compute/network
resources were verified deleted. The declined cross-region alternative below is historical
and must not be executed. This document is not authorization for another paid session.

**Status: approved validation executed and temporary compute/network resources removed on 2026-11-26.**
See [observed results](../../../docs/evidence/kubernetes-gcp-20261126.md). L4 capacity was
unavailable; the user declined a region change. Registry images and course identities remain. This plan is a two-hour validation session,
not authorization to leave a showcase running until the December presentation. The final
showcase availability period and any later training run require a separate cost decision.

## Concrete topology

Use project `ac215-project-509705`, region `us-central1`, preferably zone `us-central1-a`.
A same-region zone substitution is acceptable only at the same machine/resource bounds.
Every new resource uses an explicitly recorded `healthops-ms5-<purpose>-<session>` name;
refuse pre-existing names instead of adopting or deleting an existing resource.

| New resource | Configuration | Purpose |
| --- | --- | --- |
| GKE Standard cluster | Zonal; one `e2-standard-2` node (2 vCPU, 8 GiB), 30 GB balanced boot disk; regular release channel; Dataplane V2; kube-dns; no autoscaling | Two API and two frontend replicas, migration Job and PostgreSQL |
| Database disk | 10 GiB RWO, synthetic namespace only | Generated demonstration history |
| GPU VM | One `g2-standard-4` (L4 24 GB, 4 vCPU, 16 GiB), 100 GB balanced disk; NVIDIA 580-compatible image; two-hour automatic STOP | Verified Q4 base plus Step 32 Writer on Ollama; vLLM remains optional |
| Dedicated VPC/subnet | New isolated network; no peering with personal environments; explicit Pod/service secondary ranges | Bound model access to the application |
| Public frontend | One global static address, GKE HTTPS Ingress, managed certificate, dynamic-IP DNS hostname or an approved existing domain | Public synthetic demonstration URL |
| Artifact Registry repository | Dedicated course images, immutable references in releases | API and frontend builds |
| Scoped identities | Separate node, model-read, build and deploy identities; keyless federation for CI | No inherited Editor/default-service-account privileges |

The model is a private shared serving dependency on the GPU VM; it is **not** a Kubernetes
GPU Pod in this topology. API, browser frontend and synthetic database run in Kubernetes.
The existing personal iOS/cloud services and all three original stopped GPU VMs remain
untouched. This choice reuses the model-serving configuration already tested on an L4.

GPU inbound access: SSH only through IAP and model port 11434 only from the new GKE Pod
range. No public model endpoint or public database/API service. Kubernetes policies constrain
API model egress to that VM's private /32. Public nodes may have outbound-capable addresses
for image downloads; no new public SSH or application NodePort rule is opened.

## Estimated cost, checked 2026-11-26

US-dollar on-demand estimates for Iowa, excluding taxes/credits. No free-tier credit is
assumed because other projects may consume the billing account's allowance.

| Component | Hourly estimate | Two-hour estimate |
| --- | ---: | ---: |
| L4 `g2-standard-4` | $0.706832 | $1.414 |
| GKE `e2-standard-2` node | $0.067011 | $0.134 |
| GKE cluster management | $0.100000 | $0.200 |
| Global load-balancer forwarding rules | $0.025000 | $0.050 |
| Two in-use VM external IPv4 addresses | $0.010000 | $0.020 |
| Subtotal before disks/storage/traffic | $0.908843 | $1.818 |

Allow additional disk charges for 140 GB total, image storage, model cross-region transfers,
load-balancer data processing and small public responses. Expected short-session total is
approximately **$2–$3**; request a **$5 spending allowance** for this validation attempt.
The allowance is an operating limit, not a cloud-enforced billing cap. Stop before extending
the session or adding resources, and report any unexpected costs or capacity requirements.

Sources: [G2 pricing](https://cloud.google.com/products/compute/pricing/accelerator-optimized),
[E2 pricing](https://cloud.google.com/products/compute/pricing/general-purpose),
[GKE management pricing](https://cloud.google.com/kubernetes-engine/pricing), and
[network pricing](https://cloud.google.com/vpc/network-pricing). The forwarding-rule address
itself is not billed as a VM external address. Model transfer and certificate provisioning
latency can vary; managed certificate provisioning may take up to an hour.

## Prepared implementation and checks

- `render.py`: non-root application/database resources, shared rate limiting, namespace and
  exact model egress boundaries. `deploy_cloud.py`: pinned cluster UID, dedicated cluster
  name, synthetic-only initialization and a separate ignored kubeconfig/state directory.
- `public_ingress.py`: frontend-only GKE routing, managed HTTPS, HTTP redirect, explicit
  readiness path and a 180-second backend timeout for the model request. It is rendering
  code prepared for this plan; the completed session subsequently verified these resources
  on GKE as recorded in the observed-results link above.
- `access.py`, `release.py` and `cd.yml`: scoped release RBAC, CI-success/main-only federation,
  immutable images, migration, readiness, real-model verification and image rollback.
- Model preparation must verify the base/Writer hashes documented in the L4 comparison.
  No real database values are needed for any stage.

After approval, record all created resource IDs before deploying. Obtain credentials into
`.local/kubernetes-cloud/config`, never the user's default kubeconfig. Keep `MS5_CD_ENABLED`
false until bootstrap, TLS and scoped-identity smoke checks pass. No service-account keys,
private tokens or model files enter Git. New IAM grants are restricted to these course
resources; do not alter existing production identities or secrets.

## Verification and teardown

1. Confirm synthetic account mode and expected model identities through the public HTTPS URL.
2. Verify the 180-second ingress configuration, browser flow, evidence cards and timing.
3. Exercise allowed and denied network paths on Dataplane V2, then scale API 2 -> 3 -> 1 -> 2.
4. Exercise a release and a deliberately failed image rollout, retaining sanitized evidence.
5. Remove the new Ingress and wait for its load-balancer resources to disappear. Remove the
   new synthetic PVC, delete the new GKE cluster/nodes, then delete the new GPU VM and its
   boot disk. Release the new address and remove the new network/firewall resources.
6. Verify absence by recorded resource IDs. Preserve the original VMs, personal database,
   existing buckets/model artifacts, repository stash and local evidence.

The GPU VM automatically stops at two hours. **GKE and load-balancer resources do not have
that VM auto-stop mechanism**: they require explicit cleanup, which this session must perform.
If work is interrupted, the remaining non-GPU infrastructure continues to cost roughly
$0.20/hour plus storage/traffic until removed. Do not claim all billing stops automatically.
Course-only registry/identity metadata retention must be agreed during approval; deleting a
registry is unnecessary for stopping compute billing, but retaining images incurs storage.

Deleting the validation environment means its URL will no longer work. It is not the final
showcase link/QR; final availability must be provisioned and verified for the event separately.

## Capacity fallback proposed during validation

The approved us-central1 zones a, b and c returned L4 stockouts; f does not offer
`g2-standard-4`. No GPU instance or GPU boot disk was created by those failed requests.
The GKE environment remains in us-central1-a.

Substitution declined by the user; do not execute: one `g2-standard-4` in us-east4-a (same-region
us-east4 alternatives if capacity requires), 100 GB balanced disk, two-hour automatic STOP,
in a new us-east4 subnet of the same isolated MS5 VPC. The firewall remains IAP-only SSH
and model access only from the GKE Pod range. There is still only one GPU VM in total,
with no changes to the original VMs or personal environment. Teardown includes the added
subnet. The overall session remains bounded by the original two-hour deadline and $5 allowance.

Google Cloud Billing catalog queried on 2026-11-26 reports Virginia on-demand component
rates of $0.024906389/vCPU-hour, $0.002917862/GiB-hour and $0.558206460/L4-hour.
For four CPUs and 16 GiB this is **$0.704517808/hour** before disk/IPv4/traffic. Cross-region
request traffic is small; model files may be transferred separately. Expected full session
remains approximately $2–$3, with the original $5 allowance unchanged. Rates are observed
catalog quotes, not an invoice or a guarantee of capacity.
