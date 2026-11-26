"""Container provenance must bind the full commit and include untracked implementation work."""

import importlib.util
import subprocess
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "source_revision", Path(__file__).parents[1] / "source_revision.py"
)
source = importlib.util.module_from_spec(spec)
spec.loader.exec_module(source)


def test_revision_includes_untracked_and_modified_source_without_tag_names(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert source.revision() == "unknown"
    subprocess.run(["git", "init", "-q"], check=True)
    (tmp_path / "source.py").write_text("VERSION = 1\n")
    subprocess.run(["git", "add", "source.py"], check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Synthetic Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "Synthetic fixture",
        ],
        check=True,
    )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(["git", "tag", "fixture-release"], check=True)
    assert source.revision() == commit and len(commit) == 40
    (tmp_path / "new_source.py").write_text("VERSION = 2\n")
    assert source.revision() == commit + "-dirty"
    (tmp_path / "new_source.py").unlink()
    (tmp_path / "source.py").write_text("VERSION = 2\n")
    assert source.revision() == commit + "-dirty"
