# Reproduce the Gemini deployment on GKE

Use a dedicated zonal GKE Standard cluster, Dataplane V2, kube-dns, a subnet with
Private Google Access, and Workload Identity Federation for GKE. The bootstrap uses
the global Vertex endpoint. The API service account can request short-lived Google
credentials through the GKE metadata server. Its network policy permits that server
and the private Google API VIP on HTTPS. SQL and the API remain ClusterIP services.

Use a fresh session name and a synthetic namespace. The example assumes a project with
billing, Vertex AI and Kubernetes Engine enabled, an existing Artifact Registry repository,
and a node service account with the GKE node role and read permission on the repository.
The operator needs Docker Buildx, gcloud, the GKE auth plugin, kubectl, Python 3.12 and uv.

```bash
export PROJECT=your-project REGION=us-central1 ZONE=us-central1-a
export NAME=healthops-ms5-your-session REGISTRY_REPO=your-repository
export NODE_SA=your-node-service-account
export KUBECONFIG="$PWD/.local/$NAME/config"
mkdir -p "$(dirname "$KUBECONFIG")"
REG="$REGION-docker.pkg.dev/$PROJECT/$REGISTRY_REPO"
TAG=$(git rev-parse --short=12 HEAD)
gcloud auth configure-docker "$REGION-docker.pkg.dev"
docker buildx build --platform linux/amd64 --push -t "$REG/api:$TAG" src/api-service
docker buildx build --platform linux/amd64 --push -t "$REG/web:$TAG" src/web-frontend

gcloud compute networks create "$NAME" --subnet-mode custom --project "$PROJECT"
gcloud compute networks subnets create "$NAME" --network "$NAME" --region "$REGION" \
  --range 10.88.0.0/24 --secondary-range pods=10.89.0.0/20,services=10.90.0.0/24 \
  --enable-private-ip-google-access --project "$PROJECT"
gcloud container clusters create "$NAME" --project "$PROJECT" --zone "$ZONE" \
  --machine-type e2-standard-2 --num-nodes 1 --disk-size 30 --disk-type pd-balanced \
  --enable-ip-alias --network "$NAME" --subnetwork "$NAME" --cluster-secondary-range-name pods \
  --services-secondary-range-name services --enable-dataplane-v2 --release-channel regular \
  --workload-pool "$PROJECT.svc.id.goog" --service-account "$NODE_SA" --scopes cloud-platform
gcloud container clusters get-credentials "$NAME" --project "$PROJECT" --zone "$ZONE"
NUM=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
MEMBER="principal://iam.googleapis.com/projects/$NUM/locations/global/workloadIdentityPools/$PROJECT.svc.id.goog/subject/ns/healthops-demo/sa/vertex-api"
UNTIL=$(python3 -c 'from datetime import datetime,UTC,timedelta; print((datetime.now(UTC)+timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))')
COND="title=$NAME,expression=request.time < timestamp('$UNTIL')"
gcloud projects add-iam-policy-binding "$PROJECT" --member="$MEMBER" --role=roles/aiplatform.user --condition="$COND"
gcloud compute addresses create "$NAME" --global --project "$PROJECT"
IP=$(gcloud compute addresses describe "$NAME" --global --project "$PROJECT" --format='value(address)')
# Use a DNS hostname resolving to IP that supports managed certificate issuance.
ORIGIN="https://${IP//./-}.sslip.io"
digest() { gcloud artifacts docker images describe "$REG/$1:$TAG" --project "$PROJECT" --format='value(image_summary.fully_qualified_digest)'; }
K=src/deployment/kubernetes
python3 "$K/deploy_cloud.py" --context "$(kubectl config current-context)" \
  --expected-cluster-uid "$(kubectl get ns kube-system -o jsonpath='{.metadata.uid}')" \
  --api-image "$(digest api)" --web-image "$(digest web)" --public-origin "$ORIGIN" \
  --kubeconfig "$KUBECONFIG" --output "$PWD/.local/$NAME/demo-state"
python3 "$K/public_ingress.py" --origin "$ORIGIN" --address-name "$NAME" | kubectl apply -f -
kubectl -n healthops-demo get deploy,sts,pvc,hpa,ingress,managedcertificate
```

The HPA measures API CPU relative to its request. The default range is two to four Pods
at a target of 65%. A request waiting for Vertex can use little CPU. Check model
rate limits, application busy responses and p95 latency separately when sizing a class
demo. PostgreSQL owns one persistent volume and one writable primary. Each extra API
process can open additional database connections. No class-size capacity is implied.

To demonstrate manual scaling, temporarily remove the HPA, use
`kubectl -n healthops-demo scale deployment/demo-api --replicas=3`, wait for rollout,
then repeat with one replica. Rerunning the bootstrap restores the configured minimum and HPA.
The workload-level identity is shared by identically named service accounts in the same
project pool. Use a dedicated project or constrain IAM further for long-lived installations.

## Long-lived installation for continuous delivery

The commands above describe a two-hour validation session. The CD target runs the same
bootstrap with these differences, so that every merge to `main` can deploy without an
operator:

- Cluster, network, subnet and address share one name, `healthops-ms5-cd`. The deploy
  identity's Cluster Viewer binding is conditioned on exactly that cluster resource. IAM
  checks a zonal cluster under its `zones/` name, so the condition must list it; the first CD
  run failed at `get-gke-credentials` while the condition named only the `locations/` form:

  ```text
  resource.name in ['projects/PROJECT/zones/ZONE/clusters/healthops-ms5-cd',
                    'projects/PROJECT/locations/ZONE/clusters/healthops-ms5-cd']
  ```
- The API's Kubernetes identity (`ns/healthops-demo/sa/vertex-api`) holds Vertex AI User and
  Cloud Trace Agent without an expiry condition. Traces use the private Google API address
  through the same `hostAliases` entry and network policy as Vertex.
- The evaluation identity `healthops-ms5-eval` holds Vertex AI User and can be assumed only
  through the repository's existing GitHub provider (the CD workflow on `main`).
- After the bootstrap, apply the release RBAC for the deploy identity:
  `python3 access.py --service-account "$DEPLOY_SA" | kubectl apply -f -`.
- Record the kube-system namespace UID and the HTTPS origin as `MS5_CLUSTER_UID` and
  `MS5_PUBLIC_ORIGIN`, then set the variables listed in [DELIVERY.md](DELIVERY.md).

Teardown follows the section below, plus removing the two unconditional bindings, the eval
identity's bindings and the deploy identity's conditional Cluster Viewer binding.

## End the validation session

Delete the Ingress first and wait for the GKE controller to release the forwarding rules
and backend services. Record the PVC's bound PV and disk before deleting the namespace.
Verify that the dynamically provisioned disk disappears. Then delete the cluster, release the
address, remove the session's IAM binding, and delete the subnet and network.

```bash
kubectl -n healthops-demo delete ingress showcase
kubectl -n healthops-demo get pvc -o wide
kubectl delete namespace healthops-demo
gcloud compute forwarding-rules list --project "$PROJECT" --filter="IPAddress=$IP"
gcloud container clusters delete "$NAME" --zone "$ZONE" --project "$PROJECT" --quiet
gcloud compute addresses delete "$NAME" --global --project "$PROJECT" --quiet
gcloud projects remove-iam-policy-binding "$PROJECT" --role=roles/aiplatform.user --member="$MEMBER" --condition="$COND"
gcloud compute networks subnets delete "$NAME" --region "$REGION" --project "$PROJECT" --quiet
gcloud compute networks delete "$NAME" --project "$PROJECT" --quiet
```

Use a disposable repository for builds that must be removed after acceptance. A shared
repository with immutable tags retains tagged digests. For a mutable repository, remove
session-specific registry images after checking their digests and tags. Keep existing
shared images, identities and repositories. The temporary public URL expires at teardown.
