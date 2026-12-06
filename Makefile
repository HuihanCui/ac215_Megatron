# HealthOps shortcuts. Run from the repository root. One command per pipeline:
#   make run        data pipeline in containers (raw -> canonical -> synthetic)
#   make rag        RAG corpus: fetch sources, chunk, embed (host Ollama) and store in pgvector
#   make app        application: PostgreSQL, migrations and the API on 127.0.0.1:8000
#   make train-smoke  reconciliation models on 20 synthetic users (local check before Vertex AI)
#   make train      the same on the whole synthetic version
#   make train-vertex  the same as a Vertex AI custom job (image via Cloud Build; see src/model-training/README.md)
#   make pipeline      Vertex AI Pipeline: prepare -> transformer per window on GPU -> compare (src/ml-workflow)
# First-time setup on a new machine, all three in order:
#   make all        dvc-pull -> run -> rag -> app
# Data versioning:
#   make dvc-track  version every built dataset with DVC and push it to the DVC remote
#   make dvc-pull   fetch the datasets that the committed .dvc pointers describe

# The commit (with -dirty when there are uncommitted changes) is written into every manifest.
ifneq ($(filter web-demo web-demo-external web-demo-vllm delivery-check,$(MAKECMDGOALS)),)
# These targets do not produce dataset manifests; avoid scanning synced worktrees.
GIT_COMMIT := $(shell git --git-dir=.git rev-parse --short HEAD 2>/dev/null || echo unknown)
else
GIT_COMMIT := $(shell python3 scripts/source_revision.py)
endif
HOST_UID := $(shell id -u)
HOST_GID := $(shell id -g)
export GIT_COMMIT HOST_UID HOST_GID
DVC ?= uvx --from "dvc[gs]==3.67.1" dvc
DELIVERY_VIDEO ?= .local/delivery-video/healthops-ms5-local-draft.mp4
FFMPEG ?= ffmpeg

.PHONY: delivery-check
delivery-check:
	python3 scripts/check_delivery.py --video "$(DELIVERY_VIDEO)" --ffmpeg "$(FFMPEG)" --output .local/delivery/material-check.json

.PHONY: run data rag app all dvc-track dvc-pull synthetic-import train-smoke train train-vertex pipeline

.PHONY: web-demo web-demo-stop web-demo-external
CPU_DEMO = docker compose -f docker-compose.yml -f compose.web-demo-cpu.yml --profile web-demo

VERTEX_DEMO = docker compose -f docker-compose.yml -f compose.web-demo-vertex.yml --profile web-demo
.PHONY: web-demo-vertex web-demo-cpu
web-demo: web-demo-vertex

web-demo-vertex:
	mkdir -p src/api-service/.local/web-demo
	$(VERTEX_DEMO) up -d --build --wait demo-api
	$(VERTEX_DEMO) run --rm --no-deps demo-init
	$(VERTEX_DEMO) up -d --build --no-deps --wait web-frontend
	@echo "Gemini demo ready at http://localhost:3000 (API at http://localhost:8001)."

web-demo-cpu:
	@memory=$$(docker info --format '{{.MemTotal}}'); \
	  [ "$$memory" -ge 14000000000 ] || { echo "The full CPU demo needs at least 14 GB assigned to Docker (16 GB recommended). Increase Docker Desktop Resources > Memory, then retry."; exit 1; }
	mkdir -p src/api-service/.local/web-demo .local/web-demo
	$(CPU_DEMO) build demo-artifacts demo-migrate demo-api demo-init web-frontend
	@echo "Preparing and verifying about 10.3 GB of pinned models; first startup may take several minutes."
	$(CPU_DEMO) up -d --wait demo-api || { $(CPU_DEMO) logs --tail=30 demo-artifacts; exit 1; }
	$(CPU_DEMO) run --rm --no-deps demo-init
	$(CPU_DEMO) up -d --no-deps --wait --wait-timeout 90 web-frontend
	@if [ "$${WEB_DEMO_SMOKE:-true}" = "true" ]; then \
	  $(CPU_DEMO) exec -T -e WEB_DEMO_SMOKE_OUTPUT=/tmp/demo-smoke.json -e WEB_DEMO_SMOKE_TIMEOUT=1260 web-frontend python - < scripts/smoke_web_demo.py && \
	  $(CPU_DEMO) cp web-frontend:/tmp/demo-smoke.json .local/web-demo/smoke.json; \
	fi
	@echo "CPU demo ready: http://localhost:3000 (no account token needed)."

# Explicit developer entry for already prepared external model servers.
web-demo-external:
	python3 scripts/prepare_demo_reconciliation.py
	@if [ "$${WEB_DEMO_MODEL_BACKEND:-ollama}" = "vllm" ]; then python3 scripts/check_vllm_demo.py; else python3 scripts/prepare_web_models.py; fi
	mkdir -p src/api-service/.local/web-demo
	docker compose --profile web-demo up -d --build demo-api
	docker compose --profile web-demo run --rm --build demo-init
	docker compose --profile web-demo up -d --build web-frontend
	@for i in $$(seq 30); do \
	  curl -fsS http://127.0.0.1:3000/health/ready >/dev/null 2>&1 && \
	    { echo "Web demo ready: http://localhost:3000"; \
	      echo "Open the page to enter the synthetic demo automatically. No account or token entry is needed."; exit 0; }; \
	  sleep 2; \
	done; echo "Web demo not ready; inspect docker compose logs web-frontend demo-init"; exit 1
	@if [ "$${WEB_DEMO_SMOKE:-true}" = "true" ]; then python3 scripts/smoke_web_demo.py; fi

web-demo-stop:
	$(CPU_DEMO) stop web-frontend demo-api demo-db demo-ollama

run: data

data:
	docker compose --profile data up --build --attach-dependencies data-synthesizer

# Requires the versioned synthetic parquet files (see docs/synthetic-import.md).
synthetic-import:
	mkdir -p src/api-service/.local/synthetic-import
	docker compose --profile synthetic run --rm --build synthetic-import

train-smoke:
	mkdir -p src/model-training/.local
	TRAIN_USERS=20 TRAIN_SMOKE=true docker compose --profile train run --rm --build model-training

train:
	mkdir -p src/model-training/.local
	docker compose --profile train run --rm --build model-training

train-vertex:
	src/model-training/vertex/submit.sh

# IMAGE is the CUDA build of the training image (see src/ml-workflow/README.md); PIPELINE_ARGS
# e.g. "--smoke --users 200" for the cheap first run, "--windows 14,21,30" for more windows.
pipeline:
	@test -n "$(IMAGE)" || { echo "set IMAGE=<training image with TORCH_VARIANT=cu132>"; exit 1; }
	uv run --directory src/ml-workflow healthops-pipeline --image "$(IMAGE)" --out .local/pipeline.json $(PIPELINE_ARGS)

rag:
	mkdir -p src/api-service/.local/knowledge/raw
	docker compose --profile rag run --rm --build rag-ingest

app:
	docker compose up -d --build api
	@for i in $$(seq 60); do \
	  curl -fsS http://127.0.0.1:8000/health/ready >/dev/null 2>&1 && \
	    { echo "API ready: http://127.0.0.1:8000/docs"; exit 0; }; \
	  sleep 2; \
	done; echo "API not ready after 120 s; see: docker compose logs api"; exit 1

# Committed data versions are pulled, never rebuilt under the same names (the run refuses it).
all:
	@$(MAKE) --no-print-directory dvc-pull || { \
	  echo "make all needs the committed data versions: put a copy of healthops-dvc-store next to"; \
	  echo "the repository (see data/README.md), or build new versions with new names in .env"; \
	  echo "and make run, then run make rag and make app."; exit 1; }
	$(MAKE) --no-print-directory run
	$(MAKE) --no-print-directory rag
	$(MAKE) --no-print-directory app

dvc-track:
	DVC="$(DVC)" ./scripts/dvc_track.sh

dvc-pull:
	$(DVC) pull

# Connect to an already running private vLLM endpoint; never provision a GPU here.
.PHONY: web-demo-vllm
web-demo-vllm: export WEB_DEMO_MODEL_BACKEND = vllm
web-demo-vllm: export WEB_DEMO_MODEL_BASE_URL ?= http://host.docker.internal:8003
web-demo-vllm: export WEB_DEMO_MODEL_NAME ?= Qwen/Qwen3-8B
web-demo-vllm: export WEB_DEMO_WRITER_BASE_URL ?= $(WEB_DEMO_MODEL_BASE_URL)
web-demo-vllm: export WEB_DEMO_WRITER_BACKEND = vllm
web-demo-vllm: export WEB_DEMO_WRITER_MODEL_NAME ?= healthops-writer-focused16-step32-bf16
web-demo-vllm: web-demo-external

.PHONY: web-demo-rag
# Requires nomic-embed-text at WEB_DEMO_EMBEDDING_BASE_URL; never targets the personal DB.
web-demo-rag:
	mkdir -p src/api-service/.local/knowledge
	docker compose --profile web-demo --profile demo-rag run --rm --build demo-rag-ingest
