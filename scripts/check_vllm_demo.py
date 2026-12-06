"""Check existing model endpoints before switching the isolated synthetic demo."""

import os

from prepare_web_models import MANIFEST_SHA, WRITER, request_json


def host_url(url):
    return url.replace("http://host.docker.internal:", "http://127.0.0.1:").rstrip("/")


VLLM_WRITER = "healthops-writer-focused16-step32-bf16"


def require_model(base, model, backend, *, parent=None):
    if backend == "vllm":
        payload = request_json(host_url(base), "/v1/models")
        matches = [item for item in payload.get("data", []) if item.get("id") == model]
        if not matches:
            raise ValueError("Configured vLLM model is not served by this endpoint")
        if parent is not None and matches[0].get("parent") != parent:
            raise ValueError("Step 32 must be registered as a LoRA of the configured base")
    elif backend == "ollama":
        payload = request_json(host_url(base), "/api/tags")
        matches = [item for item in payload.get("models", []) if item.get("name") == model]
        if not matches:
            raise ValueError("Configured Ollama Writer is not installed; run make web-demo first")
        if model == WRITER and matches[0].get("digest") != MANIFEST_SHA:
            raise ValueError("Step 32 Writer digest mismatch")
    else:
        raise ValueError("Demo preflight supports vllm and ollama only")


def main():
    base = os.environ.get("WEB_DEMO_MODEL_BASE_URL", "http://host.docker.internal:8003")
    model = os.environ.get("WEB_DEMO_MODEL_NAME", "Qwen/Qwen3-8B")
    writer = os.environ.get("WEB_DEMO_WRITER_MODEL_NAME", VLLM_WRITER)
    if model == writer:
        raise ValueError("Router and Step 32 Writer must have distinct served names")
    require_model(base, model, "vllm")
    require_model(
        os.environ.get("WEB_DEMO_WRITER_BASE_URL", base),
        writer,
        os.environ.get("WEB_DEMO_WRITER_BACKEND", "vllm"),
        parent=model if writer == VLLM_WRITER else None,
    )
    print("Model endpoint names verified. The real synthetic question will verify inference.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(
            f"vLLM preflight failed ({type(exc).__name__}); check endpoints and served model names."
        )
        raise SystemExit(1) from None
