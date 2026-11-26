"""Check existing model endpoints before switching the isolated synthetic demo."""

import os

from prepare_web_models import MANIFEST_SHA, WRITER, request_json


def host_url(url):
    return url.replace("http://host.docker.internal:", "http://127.0.0.1:").rstrip("/")


def require_model(base, model, backend):
    if backend == "vllm":
        payload = request_json(host_url(base), "/v1/models")
        if model not in {item.get("id") for item in payload.get("data", [])}:
            raise ValueError("Configured vLLM model is not served by this endpoint")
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
    require_model(
        os.environ.get("WEB_DEMO_MODEL_BASE_URL", "http://host.docker.internal:8003"),
        os.environ.get("WEB_DEMO_MODEL_NAME", "Qwen/Qwen3-8B"),
        "vllm",
    )
    require_model(
        os.environ.get("WEB_DEMO_WRITER_BASE_URL", "http://host.docker.internal:11434"),
        os.environ.get("WEB_DEMO_WRITER_MODEL_NAME", WRITER),
        os.environ.get("WEB_DEMO_WRITER_BACKEND", "ollama"),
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
