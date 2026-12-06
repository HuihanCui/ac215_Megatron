"""Verify load-generator overlap and identity isolation without cloud inference."""

import importlib.util
import json
import sys
import threading
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1]
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location(
    "model_concurrency", SCRIPTS / "benchmark_model_concurrency.py"
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_four_requests_reach_server_concurrently(monkeypatch):
    reached = threading.Barrier(4)
    tokens = []
    lock = threading.Lock()

    def call(base, path, token, body):
        with lock:
            tokens.append(token)
        # This times out if the generator sends serially rather than concurrently.
        reached.wait(timeout=3)
        return {
            "status": "answered",
            "completion_status": "complete",
            "narrative_status": "generated",
            "model": {"name": "base"},
            "narrative_model": {"name": "writer"},
            "cards": [{"value": 42}],
        }

    monkeypatch.setattr(bench, "call", call)
    result = bench.batch("http://localhost", ["a", "b", "c", "d"], "steps", "base", "writer")
    assert result["accepted"] == 4
    assert sorted(tokens) == ["a", "b", "c", "d"]
    assert max(r["started_ms"] for r in result["requests"]) < min(
        r["finished_ms"] for r in result["requests"]
    )


@pytest.mark.parametrize("mode", ["personal", "development", None])
def test_no_inference_for_non_synthetic_identity(tmp_path, monkeypatch, mode):
    credential = tmp_path / "credential.json"
    credential.write_text(json.dumps({"token": "synthetic-fixture"}))
    calls = []

    def call(base, path, token):
        calls.append(path)
        return {"id": "fixture", "data_mode": mode}

    monkeypatch.setattr(bench, "call", call)
    with pytest.raises(ValueError, match="synthetic"):
        bench.identities("http://localhost", [credential])
    assert calls == ["/v1/me"]


def test_duplicate_identity_is_rejected(tmp_path, monkeypatch):
    credential = tmp_path / "credential.json"
    credential.write_text(json.dumps({"token": "synthetic-fixture"}))
    monkeypatch.setattr(bench, "call", lambda *args: {"id": "same", "data_mode": "synthetic"})
    with pytest.raises(ValueError, match="distinct"):
        bench.identities("http://localhost", [credential, credential])


def test_failed_requests_are_retained_without_secret_exception_text(monkeypatch):
    def fail(*args):
        raise RuntimeError("sensitive request text")

    monkeypatch.setattr(bench, "call", fail)
    result = bench.batch("http://localhost", ["a", "b"], "steps", "base", "writer")
    assert result["accepted"] == 0
    assert len(result["requests"]) == 2
    assert "sensitive" not in json.dumps(result)
    assert all(r["error_type"] == "RuntimeError" for r in result["requests"])
