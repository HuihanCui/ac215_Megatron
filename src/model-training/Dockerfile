FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# LightGBM needs libgomp; git lets the run record the commit when the repository is mounted.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 git \
 && rm -rf /var/lib/apt/lists/*
# Pin the installer; dependencies (CPU torch, LightGBM, W&B) are pinned by uv.lock.
RUN pip install --no-cache-dir uv==0.8.17
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH"
# Data is mounted at runtime (Compose) or read from GCS (Vertex AI); nothing is baked in.
ENV DATA_ROOT=/data TRAIN_OUT=/app/.local/runs/latest WANDB_DIR=/app/.local/wandb
CMD ["healthops-train"]
