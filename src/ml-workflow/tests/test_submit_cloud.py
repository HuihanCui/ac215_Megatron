"""The submit path with the Google Cloud clients replaced by fakes; nothing is billed or sent."""

import pytest
from google.cloud import aiplatform, secretmanager

from pipeline import submit
from pipeline.pipeline import PIPELINE_NAME


def test_wandb_key_is_empty_without_a_secret_name():
    assert submit.wandb_key("proj", "") == ""


def test_wandb_key_reads_the_latest_secret_version(monkeypatch):
    class Payload:
        data = b"the-key"

    class Response:
        payload = Payload()

    class Client:
        def access_secret_version(self, name):
            assert name == "projects/proj/secrets/wandb-api-key/versions/latest"
            return Response()

    monkeypatch.setattr(secretmanager, "SecretManagerServiceClient", Client)
    assert submit.wandb_key("proj", "wandb-api-key") == "the-key"


def test_wandb_key_failure_means_offline_not_a_crash(monkeypatch, capsys):
    class Client:
        def access_secret_version(self, name):
            raise PermissionError("denied")

    monkeypatch.setattr(secretmanager, "SecretManagerServiceClient", Client)
    assert submit.wandb_key("proj", "wandb-api-key") == ""
    assert "not readable (PermissionError)" in capsys.readouterr().out


def test_git_commit_falls_back_to_the_environment(monkeypatch):
    monkeypatch.setattr(submit.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    monkeypatch.setenv("GIT_COMMIT", "abc1234")
    assert submit.git_commit() == "abc1234"


@pytest.mark.parametrize("bounded", [False, True])
def test_submit_builds_the_pipeline_job_from_the_compiled_spec(
    tmp_path, monkeypatch, capsys, bounded
):
    calls = {}

    class FakeJob:
        def __init__(self, **kwargs):
            calls["job"] = kwargs
            self.job_id = kwargs["job_id"]
            self.resource_name = "projects/p/locations/r/pipelineJobs/" + self.job_id
            self.state = "PIPELINE_STATE_SUCCEEDED"

        def submit(self, service_account):
            calls["submit"] = service_account

        def wait(self):
            calls["waited"] = True

    monkeypatch.setattr(aiplatform, "init", lambda **kwargs: calls.setdefault("init", kwargs))
    monkeypatch.setattr(aiplatform, "PipelineJob", FakeJob)
    monkeypatch.setattr(submit, "wandb_key", lambda project, secret: "the-key")
    monkeypatch.setattr(submit, "git_commit", lambda: "abc1234")

    def bounded_wait(job, seconds):
        assert seconds == 5400 and job.resource_name.endswith(job.job_id)
        calls["waited"] = True
        calls["bounded_wait"] = True
        return "PIPELINE_STATE_SUCCEEDED"

    monkeypatch.setattr(submit, "wait_for_pipeline", bounded_wait)
    out = tmp_path / "pipeline.json"
    argv = [
        "--image", "us-east4-docker.pkg.dev/proj/healthops/model-training:abc-cu132",
        "--project", "proj", "--region", "us-east4", "--bucket", "bucket",
        "--service-account", "sa@proj.iam.gserviceaccount.com",
        "--run-id", "20260101T000000Z", "--windows", "14,30", "--out", str(out), "--wait",
    ]  # fmt: skip
    if bounded:
        argv += ["--wait-timeout-seconds", "5400"]
    assert submit.main(argv) == 0
    assert calls.get("bounded_wait", False) is bounded
    assert out.exists()
    assert calls["init"] == {"project": "proj", "location": "us-east4"}
    job = calls["job"]
    assert job["display_name"] == f"{PIPELINE_NAME}-20260101T000000Z"
    assert job["job_id"] == f"{PIPELINE_NAME}-20260101T000000Z".lower()
    assert job["template_path"] == str(out)
    assert job["pipeline_root"] == "gs://bucket/pipelines"
    assert job["enable_caching"] is False
    params = job["parameter_values"]
    assert params["wandb_api_key"] == "the-key" and params["windows"] == ["14", "30"]
    assert params["run_id"] == "20260101T000000Z" and params["git_commit"] == "abc1234"
    assert calls["submit"] == "sa@proj.iam.gserviceaccount.com" and calls["waited"] is True
    printed = capsys.readouterr().out
    assert "the-key" not in printed and "'wandb_api_key': '<set>'" in printed
    assert "console.cloud.google.com/vertex-ai/locations/us-east4/pipelines/runs/" in printed
    assert "gs://bucket/pipelines/runs/20260101T000000Z/" in printed


def test_windows_must_be_integers_before_anything_is_submitted(tmp_path, monkeypatch):
    monkeypatch.setattr(submit, "wandb_key", lambda project, secret: "k")
    monkeypatch.setattr(aiplatform, "init", lambda **kwargs: pytest.fail("must not init"))
    with pytest.raises(SystemExit, match="--windows expects integers"):
        submit.main(["--image", "img", "--windows", "14,x", "--out", str(tmp_path / "p.json")])


@pytest.mark.parametrize("dirty", [False, True])
def test_full_commit_provenance_keeps_dirty_work_unpromotable(monkeypatch, dirty):
    from types import SimpleNamespace

    def run(command, **kwargs):
        return SimpleNamespace(
            stdout=("c" * 40 if command[1] == "rev-parse" else " M pipeline.py" if dirty else "")
        )

    monkeypatch.setattr(submit.subprocess, "run", run)
    assert submit.git_commit() == "c" * 40 + ("-dirty" if dirty else "")
