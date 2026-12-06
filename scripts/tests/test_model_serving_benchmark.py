"""Synthetic guards and artifact integrity, without models, databases or cloud access."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = load("model_serving_benchmark", "scripts/benchmark_model_serving.py")
artifacts = load("vllm_artifacts", "src/deployment/vllm/verify_artifacts.py")


@pytest.mark.parametrize("mode", [None, "personal", "development"])
def test_benchmark_refuses_non_synthetic_identity(mode):
    with pytest.raises(ValueError, match="synthetic"):
        bench.require_synthetic({"data_mode": mode})


def test_only_complete_real_writer_answer_is_accepted():
    bench.require_synthetic({"data_mode": "synthetic"})
    response = {
        "status": "answered",
        "completion_status": "complete",
        "narrative_status": "generated",
        "model": {"name": "synthetic-base"},
        "narrative_model": {"name": "synthetic-writer"},
        "cards": [{"kind": "daily_table"}],
        "timing": {"total_ms": 12},
    }
    result = bench.summarize(response, 15, "synthetic-base", "synthetic-writer")
    assert result["accepted"] and result["client_ms"] == 15
    assert result["timing"]["total_ms"] == 12
    assert not bench.summarize(response, 15, "other-model", "synthetic-writer")["accepted"]
    response["narrative_status"] = "fallback"
    assert not bench.summarize(response, 15, "synthetic-base", "synthetic-writer")["accepted"]


def test_verifier_hashes_each_file_and_rejects_corruption(tmp_path, monkeypatch):
    base = tmp_path / "base"
    adapter = tmp_path / "adapter"
    base.mkdir()
    adapter.mkdir()
    (base / "weights").write_bytes(b"synthetic base fixture")
    (adapter / "adapter").write_bytes(b"synthetic adapter fixture")
    (base / "healthops-snapshot.json").write_text(
        json.dumps({"files": {"weights": artifacts.digest(base / "weights")}})
    )
    monkeypatch.setattr(
        artifacts,
        "BASE_MANIFEST_SHA",
        artifacts.digest(base / "healthops-snapshot.json"),
    )
    monkeypatch.setattr(
        artifacts, "ADAPTER_HASHES", {"adapter": artifacts.digest(adapter / "adapter")}
    )
    assert artifacts.verify(base, adapter)["verified"]
    (adapter / "adapter").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum mismatch"):
        artifacts.verify(base, adapter)
    (base / "healthops-snapshot.json").write_text("{}")
    with pytest.raises(ValueError, match="manifest"):
        artifacts.verify(base, adapter)
