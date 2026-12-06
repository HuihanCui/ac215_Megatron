FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_CACHE=1
RUN pip install --no-cache-dir uv==0.8.17
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY pipeline ./pipeline
COPY README.md ./README.md
RUN uv sync --frozen --no-dev && useradd --uid 10001 --create-home workflow
USER workflow
ENV PATH="/app/.venv/bin:$PATH"
ENTRYPOINT ["healthops-pipeline"]
# The default only compiles; submission requires explicit cloud arguments and runtime identity.
CMD ["--compile-only", "--out", "/tmp/pipeline.json"]
