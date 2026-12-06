"""Demo preparation must fail closed without the accepted, pinned candidate."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "demo_reconciliation", Path(__file__).parents[1] / "prepare_demo_reconciliation.py"
)
prepare = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare)


def test_missing_bundle_is_an_operator_error_without_download(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WEB_DEMO_RECONCILE_DIR", str(tmp_path / "missing"))
    assert prepare.main() == 1
    assert "No training or download was started" in capsys.readouterr().out
    assert not (tmp_path / "missing").exists()


def test_accepted_but_different_checkpoint_cannot_be_relabeled(monkeypatch):
    # The producer gate is independently covered in pipeline/tests; test the demo's extra pin.
    def accepted(*args, **kwargs):
        assert kwargs["expected_commit"] == prepare.TRAINING_COMMIT
        assert kwargs["expected_data_version"] == "synthetic-v0.2"
        return {"model_version": "other-model", "sha256": {"transformer.pt": "0" * 64}}, {}

    monkeypatch.setattr(prepare, "read_bundle", accepted)
    with pytest.raises(ValueError, match="pinned accepted"):
        prepare.verify("illustrative-bundle")
