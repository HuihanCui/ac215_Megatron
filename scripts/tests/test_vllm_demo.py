"""Readiness checks use synthetic protocol responses, never remote models."""

import importlib.util
import os
from pathlib import Path

import pytest


def module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1]))
    spec = importlib.util.spec_from_file_location(
        "vllm_demo_test", Path(__file__).parents[1] / "check_vllm_demo.py"
    )
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def test_exact_model_and_host_gateway_translation(monkeypatch):
    check = module(monkeypatch)

    def request(base, path):
        assert (base, path) == ("http://127.0.0.1:8003", "/v1/models")
        return {"data": [{"id": "synthetic-model"}]}

    monkeypatch.setattr(check, "request_json", request)
    check.require_model("http://host.docker.internal:8003/", "synthetic-model", "vllm")
    with pytest.raises(ValueError, match="not served"):
        check.require_model("http://host.docker.internal:8003", "wrong-model", "vllm")


def test_step32_writer_digest_is_required(monkeypatch):
    check = module(monkeypatch)
    monkeypatch.setattr(
        check,
        "request_json",
        lambda *args: {"models": [{"name": check.WRITER, "digest": "wrong"}]},
    )
    with pytest.raises(ValueError, match="digest mismatch"):
        check.require_model("http://localhost:11434", check.WRITER, "ollama")
    monkeypatch.setattr(
        check,
        "request_json",
        lambda *args: {"models": [{"name": check.WRITER, "digest": check.MANIFEST_SHA}]},
    )
    check.require_model("http://localhost:11434", check.WRITER, "ollama")


def test_missing_writer_and_unsupported_backend_fail(monkeypatch):
    check = module(monkeypatch)
    monkeypatch.setattr(check, "request_json", lambda *args: {"models": []})
    with pytest.raises(ValueError, match="not installed"):
        check.require_model("http://localhost:11434", check.WRITER, "ollama")
    with pytest.raises(ValueError, match="supports"):
        check.require_model("http://localhost:8003", "synthetic", "unknown")


def test_default_preflight_requires_base_and_step32_lora_on_same_server(monkeypatch):
    check = module(monkeypatch)
    for key in list(os.environ):
        if key.startswith("WEB_DEMO_"):
            monkeypatch.delenv(key)
    calls = []

    def request(base, path):
        calls.append((base, path))
        return {
            "data": [
                {"id": "Qwen/Qwen3-8B"},
                {"id": check.VLLM_WRITER, "parent": "Qwen/Qwen3-8B"},
            ]
        }

    monkeypatch.setattr(check, "request_json", request)
    check.main()
    assert calls == [("http://127.0.0.1:8003", "/v1/models")] * 2
    monkeypatch.setattr(
        check,
        "request_json",
        lambda *args: {
            "data": [{"id": "Qwen/Qwen3-8B"}, {"id": check.VLLM_WRITER, "parent": None}]
        },
    )
    with pytest.raises(ValueError, match="registered as a LoRA"):
        check.main()
    monkeypatch.setenv("WEB_DEMO_WRITER_MODEL_NAME", "Qwen/Qwen3-8B")
    with pytest.raises(ValueError, match="distinct"):
        check.main()


@pytest.mark.parametrize("endpoint", [None, "http://private-model.test:8000"])
def test_make_vllm_exports_both_models_and_follows_endpoint_override(monkeypatch, endpoint):
    import json
    import os
    import subprocess

    for key in list(os.environ):
        if key.startswith("WEB_DEMO_"):
            monkeypatch.delenv(key)
    if endpoint:
        monkeypatch.setenv("WEB_DEMO_MODEL_BASE_URL", endpoint)
    # Replace only the startup recipe: observe Make's real target exports without Docker.
    capture = (
        "import os,json; "
        'print(json.dumps({k:v for k,v in os.environ.items() if k.startswith("WEB_DEMO_")}))'
    )
    override = f"web-demo-external:\n\t@python3 -c '{capture}'\n"
    result = subprocess.run(
        ["make", "--no-print-directory", "-f", "Makefile", "-f", "-", "web-demo-vllm"],
        input=override,
        text=True,
        capture_output=True,
        check=True,
        cwd=Path(__file__).resolve().parents[2],
    )
    env = json.loads(result.stdout)
    assert env["WEB_DEMO_MODEL_BACKEND"] == env["WEB_DEMO_WRITER_BACKEND"] == "vllm"
    assert (
        env["WEB_DEMO_MODEL_BASE_URL"]
        == env["WEB_DEMO_WRITER_BASE_URL"]
        == (endpoint or "http://host.docker.internal:8003")
    )
    assert env["WEB_DEMO_MODEL_NAME"] == "Qwen/Qwen3-8B"
    assert env["WEB_DEMO_WRITER_MODEL_NAME"] == "healthops-writer-focused16-step32-bf16"


@pytest.mark.parametrize(
    "writer,generated,accepted",
    [
        ("healthops-writer-focused16-step32-bf16", "generated", True),
        ("Qwen/Qwen3-8B", "generated", False),
        ("healthops-writer-focused16-step32-bf16", "fallback", False),
    ],
)
def test_vllm_smoke_requires_step32_generated_answer(
    monkeypatch, tmp_path, writer, generated, accepted
):
    spec = importlib.util.spec_from_file_location(
        "vllm_smoke_test", Path(__file__).parents[1] / "smoke_web_demo.py"
    )
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    monkeypatch.setenv("WEB_DEMO_MODEL_NAME", "Qwen/Qwen3-8B")
    monkeypatch.setenv("WEB_DEMO_WRITER_MODEL_NAME", "healthops-writer-focused16-step32-bf16")
    monkeypatch.setenv("WEB_DEMO_SMOKE_OUTPUT", str(tmp_path / "result.json"))

    def request(path, body=None, token=None):
        if path == "/demo-config":
            return {"end_date": "2026-11-29", "timezone": "America/New_York"}
        if path == "/demo-session":
            return {"token": "synthetic-test-only"}
        assert token == "synthetic-test-only"
        if path == "/api/v1/me":
            return {"data_mode": "synthetic"}
        if path.startswith("/api/v1/tools/reconcile?"):
            return {"artifact_sha256": smoke.CHECKPOINT_SHA, "q50": 65, "model_version": "test"}
        assert path == "/api/v1/assistant/ask"
        return {
            "status": "answered",
            "completion_status": "complete",
            "narrative_status": generated,
            "model": {"name": "Qwen/Qwen3-8B"},
            "narrative_model": {"name": writer},
            "cards": [{}],
        }

    monkeypatch.setattr(smoke, "request", request)
    if accepted:
        smoke.main()
    else:
        with pytest.raises(ValueError, match="expected contract"):
            smoke.main()
