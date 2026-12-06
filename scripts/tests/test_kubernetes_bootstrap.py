"""Operator bootstrap boundaries; never invoke kubectl or use cloud credentials."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def deploy_module(monkeypatch):
    folder = Path(__file__).parents[2] / "src/deployment/kubernetes"
    monkeypatch.syspath_prepend(str(folder))
    spec = importlib.util.spec_from_file_location(
        "kubernetes_bootstrap", folder / "deploy_local.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_refuses_local_credential_output_outside_ignored_state(deploy_module, tmp_path):
    with pytest.raises(ValueError, match="ignored"):
        deploy_module.deploy(SimpleNamespace(output=tmp_path / "public-state"))


def test_refuses_existing_namespace_without_synthetic_label(deploy_module, tmp_path, monkeypatch):
    class Cluster:
        def __init__(self, *args):
            pass

        def get(self, *args, **kwargs):
            return {"metadata": {"labels": {"healthops-data-mode": "personal"}}}

        def apply(self, *args):
            pytest.fail("Must refuse before any Kubernetes mutation")

    monkeypatch.setattr(deploy_module, "Cluster", Cluster)
    args = SimpleNamespace(output=tmp_path / ".local/state", kubectl="unused", kubeconfig="unused")
    with pytest.raises(ValueError, match="synthetic"):
        deploy_module.deploy(args)


def test_subprocess_failure_does_not_echo_secret_payload(deploy_module, monkeypatch, capsys):
    def run(command, **kwargs):
        assert command[-3:] == ["apply", "-f", "-"]
        assert "synthetic-secret-value" in kwargs["input"]
        return SimpleNamespace(returncode=1, stderr="synthetic-secret-value", stdout="")

    monkeypatch.setattr(deploy_module.subprocess, "run", run)
    cluster = deploy_module.Cluster("kubectl", "isolated-config")
    with pytest.raises(RuntimeError, match="Kubernetes operation failed: apply") as exc:
        cluster.secret("test", {"password": "synthetic-secret-value"})
    assert "synthetic-secret-value" not in str(exc.value)
    assert "synthetic-secret-value" not in capsys.readouterr().out
    assert cluster.command[-2:] == ["--context", "kind-healthops-ms5"]
