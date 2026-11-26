"""The container entry point with the network replaced by fakes, on a temporary DATA_ROOT."""

import json

import pytest
import yaml

from collector import cli, versioning

VERSION = "raw-v9"


@pytest.fixture
def raw_root(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DATA_VERSION", VERSION)
    monkeypatch.delenv("BIDSLEEP_INCLUDE_MOTION", raising=False)
    return versioning.version_dir(VERSION)


def write_synthea_info(raw_root):
    synthea = raw_root / "synthea"
    synthea.mkdir(parents=True)
    info = {
        "parameters": {"population": 3, "seed": 1},
        "source": {"name": "synthea", "license": "Apache-2.0"},
    }
    (synthea / "run_info.json").write_text(json.dumps(info))
    return info


def test_main_requires_the_synthea_output_first(raw_root):
    assert cli.main() == 1
    assert not versioning.manifest_path(VERSION).exists()


def test_main_collects_both_sources_and_writes_the_manifest_once(raw_root, monkeypatch):
    info = write_synthea_info(raw_root)
    calls = []

    def fake_nethealth(client, out):
        calls.append("nethealth")
        out.mkdir(parents=True, exist_ok=True)
        (out / "activity.csv").write_text("rows")
        return {"name": "nethealth", "verification": "md5"}

    def fake_bidsleep(client, out, include_motion, workers):
        calls.append(("bidsleep", include_motion, workers))
        out.mkdir(parents=True, exist_ok=True)
        (out / "SHA256SUMS.txt").write_text("sums")
        return {"name": "bidsleep", "include_motion": include_motion}

    monkeypatch.setattr(cli.sources, "collect_nethealth", fake_nethealth)
    monkeypatch.setattr(cli.sources, "collect_bidsleep", fake_bidsleep)
    monkeypatch.setenv("DOWNLOAD_WORKERS", "3")
    assert cli.main() == 0
    assert calls == ["nethealth", ("bidsleep", False, 3)]
    manifest = yaml.safe_load(versioning.manifest_path(VERSION).read_text())
    assert manifest["stage"] == "data-collector"
    assert [s["name"] for s in manifest["sources"]] == ["nethealth", "bidsleep", "synthea"]
    assert manifest["parameters"] == {
        "bidsleep_include_motion": False,
        "synthea": info["parameters"],
    }
    assert {f["path"] for f in manifest["files"]} == {
        "synthea/run_info.json",
        "nethealth/activity.csv",
        "bidsleep/SHA256SUMS.txt",
    }
    # A rerun with the same parameters downloads nothing and keeps the manifest.
    assert cli.main() == 0
    assert calls == ["nethealth", ("bidsleep", False, 3)]


def test_main_refuses_to_rebuild_a_version_with_other_parameters(raw_root, monkeypatch):
    write_synthea_info(raw_root)
    monkeypatch.setattr(cli.sources, "collect_nethealth", lambda client, out: {"name": "n"})
    monkeypatch.setattr(cli.sources, "collect_bidsleep", lambda client, out, m, w: {"name": "b"})
    assert cli.main() == 0
    monkeypatch.setenv("BIDSLEEP_INCLUDE_MOTION", "true")
    with pytest.raises(versioning.VersionError, match="different configuration"):
        cli.main()
