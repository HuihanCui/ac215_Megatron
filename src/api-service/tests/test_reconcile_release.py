"""Candidate API runtime checks with generated synthetic weights, not accuracy evidence."""

import hashlib
import json

import pytest
from fixture_checkpoint import write_checkpoint

from healthops.reconciliation.validate import main, validate


def test_release_check_loads_the_served_architecture_and_all_metrics(tmp_path, capsys):
    pytest.importorskip("torch")
    manifest = write_checkpoint(tmp_path)
    assert main(["--model-dir", str(tmp_path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["runtime_verified"] is True
    assert report["artifact_sha256"] == manifest["sha256"]["transformer.pt"]
    assert report["metrics_checked"] == ["sleep_duration", "steps", "resting_heart_rate"]
    assert report["window_days"] == 14
    assert "readings" not in report


def test_matching_hash_does_not_make_invalid_weights_loadable(tmp_path):
    torch = pytest.importorskip("torch")
    manifest = write_checkpoint(tmp_path)
    torch.save({"wrong_architecture": torch.zeros(1)}, tmp_path / "transformer.pt")
    manifest["sha256"]["transformer.pt"] = hashlib.sha256(
        (tmp_path / "transformer.pt").read_bytes()
    ).hexdigest()
    (tmp_path / "serving.json").write_text(json.dumps(manifest))
    with pytest.raises(RuntimeError, match="state_dict"):
        validate(tmp_path)
