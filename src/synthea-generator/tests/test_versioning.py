"""Manifest and immutability rules of the shared versioning copy, on a temporary DATA_ROOT.

The full rule set is tested in data-processor; this covers the copy used here and the
functions this container calls.
"""

import pytest
import yaml

from generator import versioning
from generator.versioning import VersionError


@pytest.fixture
def roots(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "configs"))
    (tmp_path / "configs").mkdir()
    return tmp_path


def test_configs_are_read_and_hashed_from_config_dir(roots):
    (roots / "configs" / "x.yaml").write_text("a: 1\n")
    assert versioning.load_config("x.yaml") == {"a": 1}
    assert versioning.config_hashes(["x.yaml"]) == {
        "x.yaml": versioning.sha256_file(roots / "configs" / "x.yaml")
    }


def test_invalid_versions_and_stage_mismatch_are_refused():
    with pytest.raises(VersionError, match="invalid data version"):
        versioning.check_version("v1")
    with pytest.raises(VersionError, match="not a raw version"):
        versioning.check_version("canonical-v0.1", "raw")


def test_manifest_round_trip_and_immutability(roots, monkeypatch):
    version = "raw-v3"
    folder = versioning.version_dir(version)
    folder.mkdir(parents=True)
    (folder / "patients.csv").write_text("Id\n")
    with pytest.raises(VersionError, match="has no manifest"):
        versioning.read_manifest(version)
    assert versioning.already_built(version, {}, {"p": 1}) is False
    monkeypatch.setenv("GIT_COMMIT", "deadbeef")
    path = versioning.write_manifest(version, "test", "desc", configs={}, parameters={"p": 1})
    manifest = yaml.safe_load(path.read_text())
    assert manifest["git_commit"] == "deadbeef"
    assert [f["path"] for f in manifest["files"]] == ["patients.csv"]
    assert versioning.read_manifest(version) == manifest
    assert versioning.already_built(version, {}, {"p": 1}) is True
    assert versioning.already_built(version, {}, None) is True
    with pytest.raises(VersionError, match="different configuration"):
        versioning.already_built(version, {}, {"p": 2})
    (folder / "patients.csv").write_text("changed\n")
    with pytest.raises(VersionError, match="differ from its manifest"):
        versioning.already_built(version, {}, {"p": 1})
    assert versioning.input_reference(version) == {
        "version": version,
        "manifest_sha256": versioning.sha256_file(path),
    }
