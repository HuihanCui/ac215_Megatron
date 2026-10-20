# Screenshots of running instances

Milestone 2 deliverable "screenshot of running instances" (cloud). The development VM is a
single `g2-standard-4` on Google Compute Engine with one NVIDIA L4, started on demand and
stopped after each session (two-hour auto-stop). Captures show synthetic or public data only.

| File | What it shows | Captured |
|---|---|---|
| `cloud-vm-stack.png` | On the VM over an IAP SSH tunnel: the four Compose services (`caddy`, `api`, `db` on `pgvector/pgvector:pg17`, `ollama`) running, `nvidia-smi` with `qwen3:8b` loaded on the L4 (about 9.7 GB), `ollama ps`, pgvector 0.8.7 with 570 reference chunks at migration `0004`, and container resource usage | 2026-10-20 04:15 UTC |
| `cloud-access-https.png` | From the Mac: `vm.sh status` (instance RUNNING, 100 GB disk, reserved address in use), `vm.sh verify-autostop` (2 h, STOP), `/health/ready` and `/health/live` over HTTPS with a valid Let's Encrypt certificate through Caddy, and `/docs` answering 404 because the edge blocks it by design | 2026-10-20 04:15 UTC |

How the containers reach cloud resources and credentials: the API container receives its
database URL, the Google OAuth client and the Fernet key from `.env.cloud` on the VM (never in
Git); the VM has no service account, so nothing in the stack holds Google Cloud credentials;
SSH is only possible through Identity-Aware Proxy. Procedure and observed numbers:
`docs/cloud-dev-deployment.md`.
