# Continuous delivery to the synthetic showcase

Status: configured and in use. The first release from `main` ran on 2026-12-06: the evaluation
gate and image build passed, and the deployment passed after a correction to the deploy
identity's IAM condition
([evidence](../../../docs/evidence/cd-first-release-20261206.md)).

## Trigger and trust boundary

`.github/workflows/cd.yml` runs only after CI completes successfully for a **push to main in
this repository**, and only when `MS5_CD_ENABLED=true`. A successful pull-request CI run cannot
trigger deployment. The workflow checks out the exact tested commit and runs two jobs in
parallel: `eval-gate` runs the 133-case live evaluation on synthetic accounts and decides with
`src/api-service/eval/gate.py` against the committed baseline
([rules](../../../docs/evaluation.md#release-gate)), while `images` builds and pushes the
API/frontend images. `deploy` starts only when both succeed and releases the immutable image
digests. Releases serialize; a later run does not interrupt a migration or rollback.

Use the `ms5` GitHub environment restricted to main. Workload Identity Federation must bind
this repository's immutable repository/owner IDs, the main ref and the CD workflow identity.
Do not grant access merely to an owner name, a broad repository prefix or any pull request.
Provisioning these identities and enabling cloud releases require the owner's approval.

Separate cloud service accounts:

- Build identity: Artifact Registry writer on the one showcase image repository, with no
  Kubernetes, database, Secret Manager or production permissions.
- Evaluation identity (`healthops-ms5-eval`): Vertex AI User only, for the gate's model calls.
  Its databases are the job's own service containers; it holds no cluster or registry access.
- Deploy identity: cluster-viewer access for obtaining credentials to the one showcase
  cluster, plus the Kubernetes RBAC rendered by `access.py`. No registry write or provisioning
  permission, and no service-account JSON keys. Grant federation impersonation only to the
  intended GitHub workload identity, not to the entire identity pool.
- Application Pods: no Kubernetes service-account tokens; no access to personal data services.

`access.py` permits reading the two namespace identities, the known API configuration,
patching the two application Deployments, and creating/watching migration Jobs only in
`healthops-demo`. It does not grant Secret reads, namespace deletion or cluster administration.
A principal able to create workloads can still consume namespace secrets through those
workloads; therefore this entire namespace must contain synthetic resources only. Namespace
RBAC is not a boundary between secrets within the same namespace.

The auth/get-credentials actions use short-lived federation credentials. Generated
`gha-creds-*.json` and `gha-kubeconfig-*` files are ignored and excluded from root build context.
See [Google's auth action](https://github.com/google-github-actions/auth) and
[GKE credentials action](https://github.com/google-github-actions/get-gke-credentials).

## Required repository/environment variables

| Variable | Meaning |
| --- | --- |
| `MS5_CD_ENABLED` | `true` only after approved bootstrap and smoke verification |
| `MS5_PROJECT_ID` | Approved isolated course project |
| `MS5_WIF_PROVIDER` | Full Workload Identity Federation provider resource |
| `MS5_BUILD_SERVICE_ACCOUNT` | Scoped image publisher email |
| `MS5_DEPLOY_SERVICE_ACCOUNT` | Scoped release identity email |
| `MS5_EVAL_SERVICE_ACCOUNT` | Evaluation gate identity email (Vertex AI User only) |
| `MS5_REGISTRY_HOST` | Artifact Registry hostname, such as `us-central1-docker.pkg.dev` |
| `MS5_IMAGE_PREFIX` | Registry host/project/repository prefix |
| `MS5_CLUSTER_NAME` | Dedicated GKE cluster name |
| `MS5_CLUSTER_LOCATION` | GKE region or zone |
| `MS5_CLUSTER_UID` | Observed kube-system namespace UID, pinned after bootstrap |
| `MS5_PUBLIC_ORIGIN` | Verified HTTPS origin configured in the frontend |
| `MS5_WRITER_MODEL` | Writer model checked by the release verification (`google/gemini-3.5-flash-lite` for the Vertex deployment) |

Enable flags must be repository-level variables so job admission can evaluate them before
an environment starts. Other values can be scoped to the appropriate GitHub environment.
These are configuration values, not embedded credentials. The workload-identity and cloud
resource setup is deliberately not performed by a normal application release.

## Release behavior

`release.py` verifies the context's pinned cluster UID, the synthetic namespace label and
shared PostgreSQL admission setting. It runs the new API image's additive migration in a Job
before changing Deployments. Migration failure leaves the application images untouched.
It then rolls out API and frontend, waits for readiness, and sends one real question through
the gateway. Verification requires synthetic identity, a complete answer, generated Writer
status, the expected Writer name and evidence cards. Redirects are rejected before any token
can be forwarded to another origin.

A release changes images only. The API configuration (`demo-api-config`) comes from the
bootstrap renderer, and the deploy identity can read it but not change it, so a new setting
reaches the cluster only when an operator applies the rendered configuration.

An image rollout or model verification failure restores the captured previous application
images and waits for readiness again. Schema changes are never downgraded automatically;
migrations must remain compatible with the previous application release. A rollback failure
is reported explicitly. The workflow fails rather than claiming a partially restored release.
The uploaded report contains image identifiers and verification outcomes, not credentials,
raw questions, health records or model answers.

Local runtime evidence: an intentionally nonexistent frontend image failed readiness, then
both previous images were restored and both Deployments returned to 2/2 Ready. A subsequent
release passed a real Step 32 question with two evidence cards. This is local recovery evidence;
the temporary GKE session also verified a failed-image rollback under scoped deployment RBAC.
Authenticated GitHub federation and a successful real-model cloud release remain unverified.


## Reconciliation model retention

When a reconciliation model is active, application CD must verify its artifact identity as well
as the Writer answer. The accepted model's pinned init image is retained across code-only image
updates. A model promotion additionally compares the incumbent SHA and atomically replaces its
Pod template; rollback restores that template. See the [ML workflow operations](../../ml-workflow/README.md)
and [local release evidence](../../../docs/evidence/reconciliation-local-20261126.md).


For isolated local acceptance, `--local` on `kind-healthops-ms5` additionally permits a canonical
`file:` URI for the verified bundle in an ignored `.local` directory. It must identify the exact
input folder. Cloud commands reject this scheme. The model image still requires a real immutable
content digest, and all quality/provenance checks still run. This permits local CPU validation
without inventing a GCS upload or provisioning another cloud resource.


Use `--local-forward` with `--local` to verify through a fresh ephemeral port-forward after
rollout. A pre-existing service port-forward is attached to a Pod and may disappear when that
Pod is replaced. Cloud releases use the configured HTTPS origin directly. The read-only
session handshake retries HTTP 503 at most four times, with 1/2/3-second backoffs. It does not
retry authentication denials or inference calls, and persistent initialization failures still
fail the release. See the local model evidence for the observed failures and successful retry.
