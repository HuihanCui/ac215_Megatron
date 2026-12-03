"""Diff selection never submits work or reads health records."""

import pytest

from pipeline.trigger import decide, newest_dataset, requested_dataset


@pytest.fixture
def registry(tmp_path):
    for version in ("synthetic-v0.2", "synthetic-v0.10"):
        pointer = tmp_path / "data/synthetic" / (version + ".dvc")
        manifest = tmp_path / "data/manifests" / (version + ".yaml")
        pointer.parent.mkdir(parents=True, exist_ok=True)
        manifest.parent.mkdir(parents=True, exist_ok=True)
        pointer.write_text("outs: []\n")
        manifest.write_text(f"version: {version}\n")
    return tmp_path


def test_numeric_dataset_version_and_code_change(registry):
    result = decide({"files": ["src/model-training/training/windows.py"]}, registry)
    assert result["retrain"] and result["data_version"] == "synthetic-v0.10"


@pytest.mark.parametrize(
    "path",
    [
        "data/synthetic/synthetic-v0.10.dvc",
        "data/manifests/synthetic-v0.10.yaml",
        "src/api-service/healthops/reconciliation/model.py",
        "src/model-training/Dockerfile",
    ],
)
def test_registered_data_or_serving_training_contract_triggers(registry, path):
    assert decide({"files": [path]}, registry)["retrain"]


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "docs/delivery/blog-draft.md",
        "src/web-frontend/web/static/app.js",
        "src/model-training/writer_dpo/train.py",
    ],
)
def test_unrelated_changes_do_not_spend_training_compute(registry, path):
    assert not decide({"files": [path]}, registry)["retrain"]


def test_stale_ci_completion_cannot_launch_training(registry):
    assert not decide({"stale": True, "initial": True, "files": []}, registry)["retrain"]
    assert decide({"initial": True, "files": []}, registry)["retrain"]
    assert decide({"incomplete_diff": True, "files": []}, registry)["retrain"]


def test_incomplete_dataset_registration_is_not_silently_ignored(registry):
    (registry / "data/manifests/synthetic-v0.10.yaml").unlink()
    with pytest.raises(ValueError, match="registration"):
        newest_dataset(registry)


def test_manual_start_takes_the_newest_or_the_named_registered_version(registry):
    result = decide({"manual": True}, registry)
    assert result["retrain"] and result["data_version"] == "synthetic-v0.10"
    assert result["reason"] == "started by hand"
    named = decide({"manual": True, "requested_version": "synthetic-v0.2"}, registry)
    assert named["retrain"] and named["data_version"] == "synthetic-v0.2"


def test_manual_start_refuses_an_unregistered_version(registry):
    with pytest.raises(ValueError, match="not a registered"):
        requested_dataset(registry, "synthetic-v9.9")
    with pytest.raises(ValueError, match="not a registered"):
        decide({"manual": True, "requested_version": "synthetic-v0.2.dvc"}, registry)
