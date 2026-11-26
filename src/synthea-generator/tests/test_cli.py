"""The container entry point with the Java process replaced by a fake; no JVM, no network."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from generator import cli, versioning

VERSION = "raw-v9"
SETTINGS = {
    "population": 7,
    "seed": 215,
    "min_age": 18,
    "max_age": 80,
    "reference_date": "2026-09-30",
    "state": "Massachusetts",
}


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "configs"))
    monkeypatch.setenv("OUTPUT_DATA_VERSION", VERSION)
    monkeypatch.setenv("SYNTHEA_VERSION", "v3.3.0")
    monkeypatch.setenv("SYNTHEA_JAR", "/opt/synthea.jar")
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "baseline.yaml").write_text(yaml.safe_dump({"synthea": SETTINGS}))
    return tmp_path


class FakeSynthea:
    """Records the command and writes CSV tables into the export directory Synthea was given."""

    def __init__(self):
        self.commands = []

    def __call__(self, command, check, stdout):
        assert check is True and stdout is subprocess.DEVNULL
        self.commands.append(command)
        scratch = Path(command[command.index("--exporter.baseDirectory") + 1])
        (scratch / "csv").mkdir(parents=True)
        for name in (*cli.KEEP, "encounters.csv"):
            (scratch / "csv" / name).write_text(f"{name}\n")
        return subprocess.CompletedProcess(command, 0)


def test_main_runs_synthea_with_the_configured_settings_and_keeps_three_tables(
    environment, monkeypatch
):
    fake = FakeSynthea()
    monkeypatch.setattr(cli.subprocess, "run", fake)
    assert cli.main() == 0
    command = fake.commands[0]
    assert command[:3] == ["java", "-jar", "/opt/synthea.jar"]
    for flag, value in (("-p", "7"), ("-s", "215"), ("-cs", "215"), ("-r", "20260930")):
        assert command[command.index(flag) + 1] == value
    assert command[command.index("-a") + 1] == "18-80" and command[-1] == "Massachusetts"
    assert command[command.index("--exporter.csv.export") + 1] == "true"
    out = versioning.version_dir(VERSION) / "synthea"
    assert sorted(p.name for p in (out / "csv").iterdir()) == sorted(cli.KEEP)
    info = json.loads((out / "run_info.json").read_text())
    assert info["parameters"] == {**SETTINGS, "synthea_version": "v3.3.0"}
    assert info["source"]["name"] == "synthea" and info["source"]["tables"] == list(cli.KEEP)
    # Same settings again: nothing runs, nothing changes.
    assert cli.main() == 0
    assert len(fake.commands) == 1


def test_main_replaces_output_from_other_settings(environment, monkeypatch):
    fake = FakeSynthea()
    monkeypatch.setattr(cli.subprocess, "run", fake)
    assert cli.main() == 0
    (environment / "configs" / "baseline.yaml").write_text(
        yaml.safe_dump({"synthea": SETTINGS | {"population": 9}})
    )
    assert cli.main() == 0
    assert len(fake.commands) == 2 and fake.commands[1][fake.commands[1].index("-p") + 1] == "9"
    info = json.loads((versioning.version_dir(VERSION) / "synthea/run_info.json").read_text())
    assert info["parameters"]["population"] == 9


def test_finished_raw_version_is_immutable(environment, monkeypatch):
    fake = FakeSynthea()
    monkeypatch.setattr(cli.subprocess, "run", fake)
    assert cli.main() == 0
    # The data-collector later writes the raw manifest; the Synthea settings are recorded there.
    versioning.write_manifest(
        VERSION,
        "data-collector",
        "raw",
        parameters={"synthea": {**SETTINGS, "synthea_version": "v3.3.0"}},
    )
    assert cli.main() == 0 and len(fake.commands) == 1
    (environment / "configs" / "baseline.yaml").write_text(
        yaml.safe_dump({"synthea": SETTINGS | {"seed": 1}})
    )
    with pytest.raises(versioning.VersionError, match="other Synthea settings"):
        cli.main()
    assert len(fake.commands) == 1
