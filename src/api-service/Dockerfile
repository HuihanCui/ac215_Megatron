# syntax=docker/dockerfile:1
FROM python:3.12-slim
ARG APP_DIR=/app
WORKDIR ${APP_DIR}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_CACHE=1
# Pin the installer; application and test dependencies are pinned by uv.lock.
RUN pip install --no-cache-dir uv==0.8.17
COPY pyproject.toml uv.lock ./
ARG INSTALL_SYNTHETIC=false
ARG INSTALL_RECONCILE=false
ARG RECONCILE_MODEL_DIR=""
ENV HEALTHOPS_RECONCILE_MODEL_DIR=${RECONCILE_MODEL_DIR}
RUN extras=""; if [ "$INSTALL_SYNTHETIC" = true ]; then extras="$extras --extra synthetic"; fi; \
    if [ "$INSTALL_RECONCILE" = true ]; then extras="$extras --extra reconcile"; fi; \
    uv sync --frozen $extras --no-install-project
COPY . .
# Readable by the non-root appuser on every builder: Cloud Build's older BuildKit turned the
# symbolic COPY --chmod=u=rwX,go=rX into mode 000 (observed 2026-12-02); the Actions builder
# understood it. A plain chmod after the copy behaves the same everywhere.
RUN chmod -R u=rwX,go=rX "${APP_DIR}"
RUN extras=""; if [ "$INSTALL_SYNTHETIC" = true ]; then extras="$extras --extra synthetic"; fi; \
    if [ "$INSTALL_RECONCILE" = true ]; then extras="$extras --extra reconcile"; fi; \
    uv sync --frozen $extras && useradd --uid 10001 --create-home appuser
ARG BUNDLE_DEMO_RECONCILIATION=false
RUN if [ "$BUNDLE_DEMO_RECONCILIATION" = true ]; then \
    HEALTHOPS_DEMO_ARTIFACT_ROOT=/app/models HEALTHOPS_DEMO_RECONCILIATION_ONLY=true \
    ${APP_DIR}/.venv/bin/python -m healthops.demo_artifacts; \
    fi
RUN if [ -n "$RECONCILE_MODEL_DIR" ]; then \
    ${APP_DIR}/.venv/bin/python -m healthops.reconciliation.validate --model-dir "$RECONCILE_MODEL_DIR"; \
    fi
USER appuser
ENV PATH="${APP_DIR}/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "healthops.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
