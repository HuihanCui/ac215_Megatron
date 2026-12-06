# Replacement of the serving reconciliation model: Cloud Run, 2026-12-02/03

The synthetic-v0.3 candidate approved on the
[decision page](model-replacement-decision-20261202.md) replaced the November 7 champion in the
synthetic Cloud Run service. Observed in Cloud Shell by a team member (UTC). Synthetic data only.

## What changed

| | Before | After |
|---|---|---|
| `src/api-service/reconcile-model.json` | `20261107T231608Z/w14/transformer`, `synthetic-v0.2`, `transformer.pt` `cb1f14d6...` | `reconciliation-promotion-v1-6ca272c5afa00b68`, `synthetic-v0.3`, `transformer.pt` `6ca272c5...`, `meta.json` `3897026c...`, bundle `pipelines/runs/20261129T221845Z/promotion/` (commit `4512304`) |
| API image | `api@sha256:c9fe20b6...` (revision `healthops-ms3-api-pyfix-1113`, 2026-11-13) | `api:7b66ba8-reconcile-v03` = `api@sha256:7063f222326efbffd18ddc008e6d36566ea32ea75c701430c6bcccbe69441ff2` (Cloud Build `8cec75d2`, 3 min 15 s) |
| Cloud Run service `healthops-ms3-api` (us-east4) | 100 % `pyfix-1113` | 100 % `healthops-ms3-api-00024-rqq`, Ready at 2026-12-03 00:01:16 UTC, image-only change: every environment variable, the database secret, network and service account kept; `HEALTHOPS_RECONCILE_MODEL_DIR=/app/models/reconcile` was already set |
| Next champion bundle | `pipelines/champions/20261107T231608Z-w14/` | `pipelines/champions/20261129T221845Z-w14/` (`transformer.pt`, `meta.json`, `serving.json`) |

Criterion 10 (serving compatibility): the build downloaded both files from the manifest's URI
and verified both SHA-256 values before packaging (`cloudbuild-reconcile.yaml`); the API
verifies them again when it constructs the predictor at startup, and the revision became Ready,
which it cannot without that. An import check inside the image before deployment printed
`main ok` and listed the three model files readable by `appuser`.

Rollback at any time: `gcloud run services update-traffic healthops-ms3-api --region=us-east4
--to-revisions=healthops-ms3-api-pyfix-1113=100`. The failed revision `00023-jbh` (see below)
carries no traffic.

## Two build problems found and fixed on the way

1. The reconcile build (`cloudbuild-reconcile.yaml`) failed in its Docker step: the API
   Dockerfile had gained `COPY --chmod`, which needs BuildKit. Fixed by enabling BuildKit in
   both Cloud Run build configs (commit `010d357`). The model download and checksum steps had
   already passed.
2. The next image built and its revision `00023-jbh` reported Ready while idle, but when
   traffic was routed to it the container exited with `Could not import module "healthops.main"`.
   Inside the image every copied file and folder had mode `000`: Cloud Build's docker builder
   (an older BuildKit) turned the symbolic `COPY --chmod=u=rwX,go=rX` into no permissions, so
   the non-root `appuser` could read neither the code nor the model; the GitHub Actions builder
   had applied the same line correctly. Fixed with a `RUN chmod -R u=rwX,go=rX /app` after the
   copy (commit `7b66ba8`), which behaves the same on every builder. Traffic never left
   `pyfix-1113` during either failure.

## Published as a GitHub release

[`reconciliation-v0.3-models-v1`](https://github.com/HuihanCui/ac215_Megatron/releases/tag/reconciliation-v0.3-models-v1)
(2026-12-03 00:09 UTC, target `milestone4`): `transformer.pt`, `meta.json`, `serving.json`,
`evaluation.json`, the test-set report, the two held-out comparisons, `MODEL-NOTICE.md` and
`SHA256SUMS`. All nine assets were downloaded anonymously afterwards and matched `SHA256SUMS`;
the weights and `meta.json` match the hashes in `serving.json`. The MS4 demo release
`ms4-models-v1` (15 assets, the previous reconciliation checkpoint among them) is unchanged and
is still what `make web-demo` reads through `demo-artifacts.json`.

## Classroom demo VM (2026-12-03)

The QR-code classroom demo is a separate stack: VM `healthops-classroom-dec26` (us-central1-a)
running three containers started with `docker run` (`demo-api`, `demo-web`, `demo-db`), the API
image `healthops-class-api:apple-label-1202` built from the repository checkout at `334efac`
with a classroom overlay, and the reconciliation model baked in at build time from
`src/api-service/healthops/demo-artifacts.json`. That lock pinned the MS4 checkpoint
`reconciliation-promotion-v1-aa0ade6eaac5c5c8` (release `ms4-models-v1`), so the demo kept
answering with the v0.2 model after the Cloud Run replacement.

Done: the lock now pins the four files of release `reconciliation-v0.3-models-v1` (commit
`3bd144b`; `ms4-models-v1` itself is unchanged). On the VM, the release files were downloaded
and checked against `SHA256SUMS`, a model-only overlay image
`healthops-class-api:reconcile-v03-1203` (`FROM` the running image, the four files copied over,
`healthops.reconciliation.validate` run at build) was built, and `demo-api` was recreated from
it with the same network, environment file, user, mounts and command; `demo-web` and `demo-db`
were not touched. The container reports `Application startup complete`, `/health/ready` answers,
and its `serving.json` reads `reconciliation-promotion-v1-6ca272c5afa00b68` (about 03:20 UTC).
The operator subsequently reported removing the previous container. The VM checkout was updated to `3bd144b`. The classroom's own incumbent (`aa0ade6e`) was not scored against
the candidate; the comparisons above are against the Cloud Run champion.

### Public classroom verification

On 2026-12-03 at approximately 17:56 UTC, a fresh browser session opened the public
[classroom URL](https://healthops-classroom-799925593771.us-central1.run.app) encoded in the QR
code and submitted “For my step counts yesterday, which device should I trust?” through the
Assistant. The reconciliation card in the successful `POST /api/v1/assistant/ask` response
reported `model_version=reconciliation-promotion-v1-6ca272c5afa00b68`. The expanded evidence
card displayed Apple Health (9,032 steps), Google Health (12,021 steps), and a model estimate
of 10,730 steps with a nominal 90% interval of 9,760–11,899.

## Pending

The independent Cloud Run service still needs an authenticated `GET /v1/tools/reconcile`
response to verify the served version. On 2026-12-03, its IAM-authenticated readiness endpoint
returned HTTP 503. Cloud SQL instance `healthops-ms3-synthetic` reported `STOPPED` with
activation policy `NEVER`. The classroom check above used the classroom API only.

## Monitoring from here

As the procedure defines it: every future retraining runs the pipeline with
`--champion-bundle .../pipelines/champions/20261129T221845Z-w14`, the two `healthops-holdout`
comparisons (the frozen v0.2 test users and the new validation users) and a dated evidence file
with the same tables, so each candidate is compared with this model on the same users. The Cloud
Monitoring dashboard and 5xx alert in `src/deployment/monitoring/` watch the API's availability.
