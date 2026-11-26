"""Model provisioning tests use tiny artificial blobs, never model weights or the network."""

import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "web_models", Path(__file__).parents[1] / "prepare_web_models.py"
)
models = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(models)


def bundle(tmp_path, monkeypatch):
    source = tmp_path / "bundle"
    blob = source / "blobs" / "fixture"
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"synthetic model blob")
    sha = models.digest(blob)
    blob = blob.rename(blob.with_name("sha256-" + sha))
    manifest = source / models.MANIFEST_PATH
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"config": {"digest": "sha256:" + sha}, "layers": []})
    )
    monkeypatch.setattr(models, "MANIFEST_SHA", models.digest(manifest))
    return source, blob


def test_verified_bundle_import_is_idempotent(tmp_path, monkeypatch):
    source, blob = bundle(tmp_path, monkeypatch)
    target = tmp_path / "store"
    models.install_writer(source, target)
    models.install_writer(source, target)
    assert (target / models.MANIFEST_PATH).read_bytes() == (
        source / models.MANIFEST_PATH
    ).read_bytes()
    assert (target / "blobs" / blob.name).read_bytes() == blob.read_bytes()


@pytest.mark.parametrize("corrupt", ["manifest", "blob"])
def test_corrupt_bundle_does_not_publish_model(tmp_path, monkeypatch, corrupt):
    source, blob = bundle(tmp_path, monkeypatch)
    (blob if corrupt == "blob" else source / models.MANIFEST_PATH).write_bytes(
        b"corrupted"
    )
    target = tmp_path / "store"
    with pytest.raises(ValueError):
        models.install_writer(source, target)
    assert not target.exists()


@pytest.mark.parametrize(
    "scenario", ["ready", "pull_base", "start_daemon", "wrong_writer"]
)
def test_prepare_reuses_models_or_prepares_only_missing_local_components(
    tmp_path, monkeypatch, scenario
):
    calls = []
    environment = {
        "HEALTHOPS_ASSISTANT_MODEL_BASE_URL": "http://host.docker.internal:11434",
        "HEALTHOPS_ASSISTANT_WRITER_MODEL_NAME": models.WRITER,
        "HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED": "true",
    }
    monkeypatch.setattr(models, "ROOT", tmp_path)
    monkeypatch.setattr(models.shutil, "which", lambda name: "/usr/bin/ollama")
    monkeypatch.setattr(
        models.subprocess, "run", lambda command, **kw: calls.append(command)
    )
    monkeypatch.setattr(
        models.subprocess,
        "check_output",
        lambda *a, **kw: json.dumps(
            {"services": {"demo-api": {"environment": environment}}}
        ).encode(),
    )
    probes = []

    def tags(*args):
        probes.append(args)
        if scenario == "start_daemon" and len(probes) == 1:
            raise OSError("offline")
        result = [
            {
                "name": models.WRITER,
                "digest": "wrong"
                if scenario == "wrong_writer"
                else models.MANIFEST_SHA,
            }
        ]
        if scenario != "pull_base":
            result.append({"name": "qwen3:8b", "digest": "base"})
        return {"models": result}

    monkeypatch.setattr(models, "request_json", tags)

    def start(command, **kw):
        calls.append(command)
        assert kw["env"]["OLLAMA_HOST"] == "127.0.0.1:11434"
        return type("Process", (), {"pid": 12345})()

    monkeypatch.setattr(models.subprocess, "Popen", start)
    if scenario == "wrong_writer":
        with pytest.raises(ValueError, match="wrong digest"):
            models.prepare()
    else:
        models.prepare()
    assert (["/usr/bin/ollama", "pull", "qwen3:8b"] in calls) == (
        scenario == "pull_base"
    )
    assert (["/usr/bin/ollama", "serve"] in calls) == (scenario == "start_daemon")
