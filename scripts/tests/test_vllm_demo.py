"""Readiness checks use synthetic protocol responses, never remote models."""

import importlib.util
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
