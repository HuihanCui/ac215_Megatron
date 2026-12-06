"""Artifact boundary tests use small synthetic byte strings, never actual weights."""

import hashlib
import io

import pytest

from healthops import demo_artifacts as artifacts


def entry(data=b"synthetic weights", path="ollama/blobs/fixture"):
    pieces = [data[:4], data[4:]]
    return {
        "path": path,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "parts": [
            {
                "url": f"https://example.test/part{i}",
                "size": len(p),
                "sha256": hashlib.sha256(p).hexdigest(),
            }
            for i, p in enumerate(pieces)
        ],
    }, pieces


def test_download_join_and_verified_offline_reuse(tmp_path, monkeypatch):
    record, pieces = entry()
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        return io.BytesIO(pieces[int(url[-1])])

    monkeypatch.setattr(artifacts, "urlopen", fetch)
    artifacts.install(tmp_path, record)
    artifacts.install(tmp_path, record)
    assert len(calls) == 2
    assert (tmp_path / record["path"]).read_bytes() == b"synthetic weights"


@pytest.mark.parametrize("payload", [b"", b"bad!", b"synthetic weights plus extra"])
def test_truncation_corruption_or_oversize_never_publishes(tmp_path, monkeypatch, payload):
    record, _ = entry()
    monkeypatch.setattr(artifacts, "urlopen", lambda *a, **kw: io.BytesIO(payload))
    monkeypatch.setattr(artifacts.time, "sleep", lambda _: None)
    with pytest.raises(ValueError, match="Could not verify"):
        artifacts.install(tmp_path, record)
    assert not (tmp_path / record["path"]).exists()


def test_retry_second_part_does_not_duplicate_first(tmp_path, monkeypatch):
    record, pieces = entry()
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        if len(calls) == 2:
            raise OSError("network interrupted")
        return io.BytesIO(pieces[int(url[-1])])

    monkeypatch.setattr(artifacts, "urlopen", fetch)
    monkeypatch.setattr(artifacts.time, "sleep", lambda _: None)
    artifacts.install(tmp_path, record)
    assert len(calls) == 3
    assert (tmp_path / record["path"]).read_bytes() == b"synthetic weights"


def test_corrupted_cache_is_replaced(tmp_path, monkeypatch):
    record, pieces = entry()
    target = tmp_path / record["path"]
    target.parent.mkdir(parents=True)
    target.write_bytes(b"corrupt")
    monkeypatch.setattr(artifacts, "urlopen", lambda url, **kw: io.BytesIO(pieces[int(url[-1])]))
    artifacts.install(tmp_path, record)
    assert artifacts.digest(target) == record["sha256"]


@pytest.mark.parametrize("path", ["/etc/passwd", "../escape", "ollama/../../escape", "other/file"])
def test_path_escape_rejected(tmp_path, path):
    record, _ = entry(path=path)
    with pytest.raises(ValueError, match="Invalid artifact path"):
        artifacts.install(tmp_path, record)


def test_manifests_are_installed_after_all_blobs(tmp_path, monkeypatch):
    calls = []
    manifest, _ = entry(path="ollama/manifests/model")
    blob, _ = entry()
    monkeypatch.setattr(artifacts, "install", lambda root, item: calls.append(item["path"]))
    artifacts.prepare(tmp_path, {"version": 1, "files": [manifest, blob]})
    assert calls == [blob["path"], manifest["path"]]


def test_bad_lock_and_unsafe_public_origin_rejected(tmp_path, monkeypatch):
    record, _ = entry()
    with pytest.raises(ValueError, match="Invalid artifact lock"):
        artifacts.prepare(tmp_path, {"version": 1, "files": [record, record]})
    monkeypatch.setenv("HEALTHOPS_DEMO_ARTIFACT_ORIGIN", "http://external.example")
    with pytest.raises(ValueError, match="HTTPS"):
        artifacts.download_url("https://example.test/asset")


def test_reconciliation_only_installs_independent_checkpoint(tmp_path, monkeypatch):
    paths = []
    monkeypatch.setattr(artifacts, "install", lambda root, item: paths.append(item["path"]))
    checkpoint, _ = entry(path="reconciliation/transformer.pt")
    writer, _ = entry()
    artifacts.prepare(
        tmp_path, {"version": 1, "files": [writer, checkpoint]}, reconciliation_only=True
    )
    assert paths == ["reconciliation/transformer.pt"]
