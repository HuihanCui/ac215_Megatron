# Screenshots of running instances

Milestone 2 deliverable "screenshot of running instances" (local). Everything runs on one
development machine with Docker Compose; the cloud VM described in
`docs/cloud-dev-deployment.md` runs the same Compose services and is optional. All captures
show synthetic or public data only; no personal health records appear.

| File | What it shows | Captured |
|---|---|---|
| `local-compose-stack.png` | After `docker compose up -d --build api`: the `api` and `db` (`pgvector/pgvector:pg17`) containers healthy on 127.0.0.1, `/health/ready` and `/health/live`, pgvector 0.8.7 enabled, 570 reference chunks at migration head `0004`, container resource usage and the built images (api, migrate, test, rag-ingest) | 2026-10-19, Mac M4 Pro |
| `make-rag-ingest.png` | The one-command RAG pipeline (`make rag`): database and migration start, each source verified against its manifest sha256, then chunked and embedded with `nomic-embed-text` through the host Ollama; 12 sources, 570 chunks | 2026-10-19, Mac M4 Pro |
| `api-swagger-docs.png` | The API's OpenAPI page at `http://127.0.0.1:8000/docs` served by the running container | 2026-10-19 |
| `data-pipeline-run.png` | The data pipeline (`make run`): synthea-generator, data-collector, data-processor and data-synthesizer each log their input and output data versions and the Git commit; `docker compose --profile data ps -a` shows all four exited with code 0 | 2026-10-21, WSL Ubuntu |

The data pipeline's run logs and a sample input → output are in [../evidence/](../evidence/README.md); its manifests are in `data/manifests/`.

## Milestone 3: training, pipeline and deployment

Captured from the cloud project (`ac215-project-509705`); synthetic data only. The training and
pipeline captures are of the run of record `20261107T231608Z` (Toronto, GPU).

| File | What it shows | Captured |
|---|---|---|
| `wandb-training-run.png` | W&B run `transformer-w14-synthetic-v0.2` (`7331sv3j`), Overview: the exact command (`--config '{"transformer": {"window": 14}}'`), System Hardware `GPU type NVIDIA L4, GPU count 1`, and the run group | 2026-11-07 |
| `wandb-training-gpu.png` | The same run's system charts: GPU energy and process GPU power at about 50 W (65 to 75 % of the L4's budget) for the whole 200-second training | 2026-11-07 |
| `wandb-run-group.png` | W&B run group `pipeline-synthetic-v0.2-20261107T231608Z`: the five runs of the pipeline (two training runs, their per-step baseline comparisons, the final compare run) and the compare step's command | 2026-11-07 |
| `vertex-pipeline-run.png` | Vertex AI Pipelines run `healthops-reconciliation-training-20261107t231608z`: prepare → train w14 → train w30 → compare, all succeeded | 2026-11-07 |
| `vertex-training-job-gpu.png` | Custom job `train-transformer-w14-20261107T231608Z`: machine `g2-standard-4`, accelerator NVIDIA_L4 × 1, the `74f8f6e-cu132` image and the job arguments | 2026-11-07 |
| `vertex-training-job-logs.png` | Cloud Logging (Logs Explorer, `resource.labels.job_id="1361948560651714560"`) for that job: the training program's output, the per-metric result rows and `healthops-train: done in 233s`, then the service's teardown lines | 2026-11-07 |
| `vertex-custom-jobs.png` | Vertex AI → Training → Custom jobs, region Toronto: the four jobs of the run (prepare 8 min, train w30 3 min 49 s, train w14 4 min 26 s, compare 40 s), all Finished, plus the GPU probe jobs | 2026-11-07 |
| `cloud-run-curl.png` | The deployed Cloud Run API answering an authenticated request (`/health/ready` and a tool call) | see [../evidence/cloud-run-synthetic.md](../evidence/cloud-run-synthetic.md) |

Results of the pipeline run: [../evidence/pipeline-window-comparison.md](../evidence/pipeline-window-comparison.md).
