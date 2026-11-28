# Deployment

Single-GPU development VM on Google Cloud: `cloud/` holds the Compose file, Caddyfile, startup
script and environment templates; `scripts/vm.sh` wraps gcloud (billable actions require
`--yes`) and `scripts/remote.sh` runs on the VM. Procedure, costs and observed numbers are in
[docs/cloud-dev-deployment.md](../../docs/cloud-dev-deployment.md).

The separate synthetic Cloud Run / Cloud SQL deployment is documented in [cloud-run/README.md](cloud-run/README.md).
It uses a dedicated model VM; the previous personal-history database is not part of this environment.

Optional GPU inference: [vLLM adapter and private server recipe](vllm/README.md).

Context LLM for synthetic data generation (vLLM on a Cloud Run L4, created for one build and
deleted after it): [context-llm/README.md](context-llm/README.md).

Data pipeline in the cloud (the four data containers as Vertex AI custom jobs on the team
bucket, for the 50,000-user versions): [data-pipeline/README.md](data-pipeline/README.md).
