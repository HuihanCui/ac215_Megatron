"""Version names, paths, manifests and the immutability rule, on a temporary DATA_ROOT.

The module is copied verbatim into every data container (AGENTS.md); the last test keeps the
copies identical so this suite covers all of them.
"""

from pathlib import Path

import pytest
import yaml

from processor import versioning
from processor.versioning import VersionError

SRC = Path(__file__).resolve().parents[2]


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "configs"))
    (tmp_path / "configs").mkdir()
    return tmp_path / "data"


@pytest.mark.parametrize("version", ["raw-v1", "canonical-v0.1", "synthetic-v0.2.3"])
def test_valid_versions_map_to_their_stage_folder(data_root, version):
    stage = version.split("-")[0]
    assert versioning.check_version(version, stage) == version
    assert versioning.version_dir(version) == data_root / versioning.STAGE_DIRS[stage] / version
    assert versioning.manifest_path(version) == data_root / "manifests" / f"{version}.yaml"


@pytest.mark.parametrize("version", [None, "", "v1", "raw-1", "canonical-v", "model-v1"])
def test_invalid_versions_are_refused(version):
    with pytest.raises(VersionError, match="invalid data version"):
        versioning.check_version(version)


def test_stage_mismatch_is_refused():
    with pytest.raises(VersionError, match="not a canonical version"):
        versioning.check_version("raw-v1", "canonical")


def test_env_versions_reads_and_checks_both_variables(data_root, monkeypatch):
    monkeypatch.setenv("INPUT_DATA_VERSION", "raw-v1")
    monkeypatch.setenv("OUTPUT_DATA_VERSION", "canonical-v0.1")
    monkeypatch.setenv("GIT_COMMIT", "abc123")
    assert versioning.env_versions("test", "raw", "canonical") == ("raw-v1", "canonical-v0.1")
    assert versioning.git_commit() == "abc123"
    monkeypatch.setenv("OUTPUT_DATA_VERSION", "raw-v2")
    with pytest.raises(VersionError):
        versioning.env_versions("test", "raw", "canonical")
    monkeypatch.delenv("INPUT_DATA_VERSION")
    assert versioning.env_versions("test", None, "raw") == (None, "raw-v2")


def test_describe_files_hashes_every_file_sorted_by_relative_path(tmp_path):
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "two.txt").write_bytes(b"two")
    (tmp_path / "a.txt").write_bytes(b"one")
    files = versioning.describe_files(tmp_path)
    assert [f["path"] for f in files] == ["a.txt", "b/two.txt"]
    assert files[0]["bytes"] == 3
    assert files[0]["sha256"] == versioning.sha256_file(tmp_path / "a.txt")
    assert len(files[0]["sha256"]) == 64


def test_configs_are_read_and_hashed_from_config_dir(data_root, tmp_path):
    (tmp_path / "configs" / "x.yaml").write_text("a: 1\n")
    assert versioning.load_config("x.yaml") == {"a": 1}
    hashes = versioning.config_hashes(["x.yaml"])
    assert hashes == {"x.yaml": versioning.sha256_file(tmp_path / "configs" / "x.yaml")}


def test_manifest_round_trip_and_immutability(data_root, monkeypatch):
    version = "canonical-v0.1"
    folder = versioning.version_dir(version)
    folder.mkdir(parents=True)
    (folder / "rows.parquet").write_bytes(b"data")
    with pytest.raises(VersionError, match="has no manifest"):
        versioning.read_manifest(version)
    assert versioning.already_built(version, {}, {"p": 1}) is False
    monkeypatch.setenv("GIT_COMMIT", "deadbeef")
    path = versioning.write_manifest(
        version, "test-stage", "desc", configs={"c.yaml": "h"}, parameters={"p": 1}
    )
    manifest = yaml.safe_load(path.read_text())
    assert manifest["version"] == version and manifest["stage"] == "test-stage"
    assert manifest["git_commit"] == "deadbeef"
    assert [f["path"] for f in manifest["files"]] == ["rows.parquet"]
    assert versioning.read_manifest(version) == manifest
    # Same configuration and untouched files: nothing to do.
    assert versioning.already_built(version, {"c.yaml": "h"}, {"p": 1}) is True
    # parameters=None skips the parameter comparison only.
    assert versioning.already_built(version, {"c.yaml": "h"}, None) is True
    # Different configuration or parameters: a new version is required.
    with pytest.raises(VersionError, match="different configuration"):
        versioning.already_built(version, {"c.yaml": "other"}, {"p": 1})
    with pytest.raises(VersionError, match="different configuration"):
        versioning.already_built(version, {"c.yaml": "h"}, {"p": 2})
    # A file changed after the manifest was written.
    (folder / "rows.parquet").write_bytes(b"changed")
    with pytest.raises(VersionError, match="differ from its manifest"):
        versioning.already_built(version, {"c.yaml": "h"}, {"p": 1})


def test_input_reference_pins_the_input_manifest_hash(data_root):
    versioning.version_dir("raw-v1").mkdir(parents=True)
    path = versioning.write_manifest("raw-v1", "data-collector", "raw")
    ref = versioning.input_reference("raw-v1")
    assert ref == {"version": "raw-v1", "manifest_sha256": versioning.sha256_file(path)}


def test_versioning_and_schema_copies_are_identical_across_data_services():
    """AGENTS.md: versioning.py and schema.py are kept identical across the data services."""
    reference = SRC / "data-processor" / "processor" / "versioning.py"
    for copy in (
        SRC / "data-collector" / "collector" / "versioning.py",
        SRC / "synthea-generator" / "generator" / "versioning.py",
        SRC / "data-synthesizer" / "synthesizer" / "versioning.py",
    ):
        assert copy.read_bytes() == reference.read_bytes(), copy
    assert (SRC / "data-synthesizer" / "synthesizer" / "schema.py").read_bytes() == (
        SRC / "data-processor" / "processor" / "schema.py"
    ).read_bytes()
