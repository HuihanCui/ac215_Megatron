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

The data pipeline (`make run`) has its own run logs and manifests; see `data/README.md`.
