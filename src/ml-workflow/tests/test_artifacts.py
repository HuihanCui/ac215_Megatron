"""Candidate consumer integrity, using illustrative aggregate metadata and inert bytes."""

import copy
import json

import pytest

from pipeline.artifacts import read_bundle, sha256, stage_bundle


@pytest.fixture
def bundle(tmp_path):
    folder = tmp_path / "candidate"
    folder.mkdir()
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"version": "fixture-policy-v1"}))
    payload = {"meta.json": b'{"cfg": {}}', "transformer.pt": b"inert synthetic fixture"}
    common = {"git_commit": "a" * 40, "data_version": "synthetic-fixture-v1", "smoke": False}
    serving = {
        "model_version": "fixture-model",
        "data_version": common["data_version"],
        "common": common,
        "validation": {"fixture": True},
        "sha256": {name: sha256(data) for name, data in payload.items()},
        "policy_sha256": sha256(policy.read_bytes()),
    }
    candidate = {
        "run": "w14",
        "accepted": True,
        "common": copy.deepcopy(common),
        "validation": copy.deepcopy(serving["validation"]),
        "sha256": copy.deepcopy(serving["sha256"]),
    }
    evaluation = {
        "version": 1,
        "accepted": True,
        "selected": "w14",
        "candidates": [candidate],
        "policy": "fixture-policy-v1",
        "policy_sha256": serving["policy_sha256"],
    }
    payload["serving.json"] = json.dumps(serving).encode()
    payload["evaluation.json"] = json.dumps(evaluation).encode()
    for name, data in payload.items():
        (folder / name).write_bytes(data)
    return folder, policy


def verify(bundle, **changes):
    return read_bundle(
        *bundle,
        **(
            {"expected_commit": "a" * 40, "expected_data_version": "synthetic-fixture-v1"} | changes
        ),
    )


def test_verified_bytes_are_staged_only_in_ignored_location(bundle, tmp_path):
    folder, policy = bundle
    out = tmp_path / ".local/reconcile"
    result = stage_bundle(
        folder, out, policy, expected_commit="a" * 40, expected_data_version="synthetic-fixture-v1"
    )
    assert result["model_version"] == "fixture-model"
    assert (out / "transformer.pt").read_bytes() == (folder / "transformer.pt").read_bytes()
    with pytest.raises(ValueError, match="ignored"):
        stage_bundle(
            folder,
            tmp_path / "public",
            policy,
            expected_commit="a" * 40,
            expected_data_version="synthetic-fixture-v1",
        )


@pytest.mark.parametrize("filename", ["transformer.pt", "meta.json"])
def test_changed_bytes_reject_before_staging(bundle, filename):
    (bundle[0] / filename).write_bytes(b"modified")
    with pytest.raises(ValueError, match="checksum"):
        verify(bundle)


def test_incomplete_or_rejected_report_is_not_a_candidate(bundle):
    path = bundle[0] / "evaluation.json"
    report = json.loads(path.read_text())
    report["accepted"] = False
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="accepted completion"):
        verify(bundle)
    path.unlink()
    with pytest.raises(ValueError, match="Missing"):
        verify(bundle)


def test_different_provenance_or_policy_cannot_deploy(bundle):
    with pytest.raises(ValueError, match="provenance"):
        verify(bundle, expected_commit="b" * 40)
    with pytest.raises(ValueError, match="provenance"):
        verify(bundle, expected_data_version="synthetic-other")
    bundle[1].write_text('{"version": "other-policy"}')
    with pytest.raises(ValueError, match="different promotion policy"):
        verify(bundle)
