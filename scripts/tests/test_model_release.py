"""Synthetic release identity and HTTP evidence boundaries, without a cloud call."""

import copy
import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

FOLDER = Path(__file__).parents[2] / "src/deployment/kubernetes"
sys.path.insert(0, str(FOLDER))
snapshot = importlib.import_module("champion_snapshot")
model_release = importlib.import_module("model_release")
release = importlib.import_module("release")

sys.path.pop(0)


class MetadataCluster:
    def __init__(self, annotations=None, mode="synthetic"):
        self.annotations = annotations or {}
        self.mode = mode
        self.reads = []

    def get(self, kind, name, namespaced=True):
        self.reads.append((kind, name))
        if kind == "namespace":
            return {"metadata": {"uid": "approved", "labels": {"healthops-data-mode": self.mode}}}
        return {"spec": {"template": {"metadata": {"annotations": self.annotations}}}}


def test_champion_snapshot_reads_only_public_release_identity():
    cluster = MetadataCluster()
    assert snapshot.snapshot(cluster, "approved") == {"sha256": "none", "uri": "", "gcs_path": ""}
    cluster.annotations = {
        model_release.MODEL_SHA: "a" * 64,
        model_release.MODEL_URI: "gs://synthetic-test/pipelines/runs/ms5-123-1/promotion",
    }
    result = snapshot.snapshot(cluster, "approved")
    assert result["gcs_path"] == "/gcs/synthetic-test/pipelines/runs/ms5-123-1/promotion"
    assert all(kind in {"namespace", "deployment"} for kind, _ in cluster.reads)


@pytest.mark.parametrize("change", ["uid", "personal", "partial", "mutable", "query"])
def test_champion_snapshot_rejects_wrong_target_or_incomplete_identity(change):
    annotations = {
        model_release.MODEL_SHA: "a" * 64,
        model_release.MODEL_URI: "gs://synthetic-test/pipelines/runs/ms5-123/promotion",
    }
    cluster = MetadataCluster(annotations)
    if change == "personal":
        cluster.mode = "personal"
    elif change == "partial":
        del annotations[model_release.MODEL_SHA]
    elif change == "mutable":
        annotations[model_release.MODEL_URI] = "gs://synthetic-test/current"
    elif change == "query":
        annotations[model_release.MODEL_URI] += "?other=1"
    with pytest.raises(ValueError):
        snapshot.snapshot(cluster, "different" if change == "uid" else "approved")


def test_candidate_consumer_rechecks_provenance_and_hashes(tmp_path):
    # Reuse an explicitly inert accepted metadata fixture, then bind it to the real policy.
    spec = importlib.util.spec_from_file_location(
        "artifact_fixtures", FOLDER.parents[1] / "ml-workflow/tests/test_artifacts.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(FOLDER.parents[1] / "ml-workflow"))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    folder, policy = module.bundle.__wrapped__(tmp_path)
    policy_bytes = (
        FOLDER.parents[2] / "src/model-training/training/promotion-policy-v1.json"
    ).read_bytes()
    for filename in ("evaluation.json", "serving.json"):
        path = folder / filename
        value = json.loads(path.read_text())
        value["policy_sha256"] = module.sha256(policy_bytes)
        if filename == "evaluation.json":
            value["policy"] = json.loads(policy_bytes)["version"]
        path.write_text(json.dumps(value))
    args = {
        "commit": "a" * 40,
        "data_version": "synthetic-fixture-v1",
        "uri": "gs://synthetic-test/pipelines/runs/ms5-123/promotion",
    }
    candidate = model_release.verified_candidate(folder, **args)
    assert candidate["sha256"] == module.sha256((folder / "transformer.pt").read_bytes())
    with pytest.raises(ValueError, match="provenance"):
        model_release.verified_candidate(folder, **(args | {"commit": "b" * 40}))
    (folder / "transformer.pt").write_bytes(b"tampered synthetic fixture")
    with pytest.raises(ValueError, match="checksum"):
        model_release.verified_candidate(folder, **args)


@pytest.mark.parametrize("failure", [None, "digest", "version", "missing", "writer"])
def test_http_verification_requires_both_models_and_scoped_synthetic_identity(monkeypatch, failure):
    seen = []
    model = {"sha256": "a" * 64, "version": "fixture-v1"}

    class Opener:
        def open(self, request, timeout):
            seen.append(request)
            path = request.full_url
            if path.endswith("/demo-config"):
                body = {"end_date": "2026-11-26", "timezone": "UTC"}
            elif path.endswith("/demo-session"):
                body = {"token": "synthetic-test-token"}
            elif path.endswith("/me"):
                body = {"data_mode": "synthetic"}
            elif "/tools/reconcile?" in path:
                body = {
                    "artifact_sha256": model["sha256"],
                    "model_version": model["version"],
                    "q50": 62.0,
                }
                if failure == "digest":
                    body["artifact_sha256"] = "b" * 64
                elif failure == "version":
                    body["model_version"] = "stale"
                elif failure == "missing":
                    body["q50"] = None
            else:
                body = {
                    "status": "answered",
                    "completion_status": "complete",
                    "narrative_status": "generated",
                    "cards": [{}],
                    "narrative_model": {"name": "writer"},
                }
                if failure == "writer":
                    body["narrative_status"] = "fallback"
            return io.StringIO(json.dumps(body))

    monkeypatch.setattr(release, "build_opener", lambda *args: Opener())
    if failure:
        with pytest.raises(ValueError):
            release.verify_question(
                "http://127.0.0.1:3001", "writer", local=True, reconciliation=model
            )
    else:
        result = release.verify_question(
            "http://127.0.0.1:3001", "writer", local=True, reconciliation=model
        )
        assert result["real_model_verified"]
        assert result["reconciliation_artifact_sha256"] == model["sha256"]
        assert "synthetic-test-token" not in json.dumps(result)
    reconcile = next(r for r in seen if "/tools/reconcile?" in r.full_url)
    assert reconcile.get_header("Authorization") == "Bearer synthetic-test-token"
    assert "metric=resting_heart_rate" in reconcile.full_url


def test_atomic_template_patch_tests_previous_state_before_replacing(monkeypatch):
    cluster = release.Cluster("kubectl", "/fixture/config", "fixture")
    calls = []
    monkeypatch.setattr(cluster, "run", lambda *args: calls.append(args))
    before = {"metadata": {"annotations": {"revision": "old"}}}
    after = copy.deepcopy(before)
    after["metadata"]["annotations"]["revision"] = "new"
    cluster.set_template("demo-api", after, expected=before)
    operations = json.loads(calls[0][-1])
    assert operations == [
        {"op": "test", "path": "/spec/template", "value": before},
        {"op": "replace", "path": "/spec/template", "value": after},
    ]


def test_local_bundle_uri_is_explicit_and_cannot_enter_cloud_release(tmp_path):
    folder = tmp_path / ".local" / "accepted-run"
    folder.mkdir(parents=True)
    uri = folder.resolve().as_uri()
    assert model_release.bundle_uri(uri, local=True, folder=folder) == {"uri": uri, "gcs_path": ""}
    with pytest.raises(ValueError):
        model_release.bundle_uri(uri, folder=folder)
    with pytest.raises(ValueError):
        model_release.bundle_uri(uri, local=True, folder=folder.parent / "different")
    with pytest.raises(ValueError):
        model_release.bundle_uri(tmp_path.as_uri(), local=True)
    cluster = MetadataCluster({model_release.MODEL_SHA: "a" * 64, model_release.MODEL_URI: uri})
    with pytest.raises(ValueError):
        snapshot.snapshot(cluster, "approved")
    assert snapshot.snapshot(cluster, "approved", local=True)["uri"] == uri


@pytest.mark.parametrize("failure", [False, True])
def test_fresh_local_verification_tunnel_closes_even_when_model_check_fails(monkeypatch, failure):
    from contextlib import contextmanager

    events = []

    class Tunnel:
        def __init__(self, executable, config, context):
            assert (executable, config, context) == ("kubectl", "fixture", "kind-healthops-ms5")

        @contextmanager
        def forward(self, service, port):
            assert (service, port) == ("web-frontend", 3000)
            events.append("opened")
            try:
                yield 43123
            finally:
                events.append("closed")

    def verify(origin, model, **kwargs):
        assert origin == "http://127.0.0.1:43123" and kwargs["local"] is True
        if failure:
            raise RuntimeError("Observed model failure")
        return {"real_model_verified": True}

    monkeypatch.setattr(release, "LocalCluster", Tunnel)
    monkeypatch.setattr(release, "verify_question", verify)
    cluster = release.Cluster("kubectl", "fixture", "kind-healthops-ms5")
    if failure:
        with pytest.raises(RuntimeError):
            release.verify_application(
                cluster, "http://127.0.0.1:3001", "writer", local=True, forward=True
            )
    else:
        assert release.verify_application(
            cluster, "http://127.0.0.1:3001", "writer", local=True, forward=True
        )["real_model_verified"]
    assert events == ["opened", "closed"]
    with pytest.raises(ValueError):
        release.verify_application(cluster, "https://demo.example", "writer", forward=True)


@pytest.mark.parametrize("failures,status", [(1, 503), (4, 503), (1, 403)])
def test_session_readiness_retry_is_bounded_and_never_retries_auth_denials(
    monkeypatch, failures, status
):
    from urllib.error import HTTPError

    sessions = []
    sleeps = []
    questions = []

    class Opener:
        def open(self, request, timeout):
            path = request.full_url
            if path.endswith("/demo-config"):
                body = {"end_date": "2026-11-26", "timezone": "UTC"}
            elif path.endswith("/demo-session"):
                sessions.append(path)
                if len(sessions) <= failures:
                    raise HTTPError(path, status, "synthetic failure", {}, None)
                body = {"token": "synthetic-test-token"}
            elif path.endswith("/me"):
                body = {"data_mode": "synthetic"}
            else:
                questions.append(path)
                # Even a transient model failure must not be silently repeated.
                raise HTTPError(path, 503, "synthetic model failure", {}, None)
            return io.StringIO(json.dumps(body))

    monkeypatch.setattr(release, "build_opener", lambda *args: Opener())
    monkeypatch.setattr(release.time, "sleep", sleeps.append)
    with pytest.raises(HTTPError):
        release.verify_question("http://127.0.0.1:3001", "writer", local=True)
    assert len(sessions) == (4 if failures == 4 else (2 if status == 503 else 1))
    assert sleeps == ([1, 2, 3] if failures == 4 else ([1] if status == 503 else []))
    assert len(questions) == (1 if failures == 1 and status == 503 else 0)
