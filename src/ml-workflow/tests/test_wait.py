"""Deterministic deadline tests: no cloud calls, sleeping or replacement jobs."""

from types import SimpleNamespace

import pytest
from google.api_core.exceptions import DeadlineExceeded, PermissionDenied, ServiceUnavailable

from pipeline.submit import parse_args
from pipeline.wait import wait_for_pipeline

NAME = "projects/synthetic-fixture/locations/us-central1/pipelineJobs/fixture"


class Clock:
    value = 0

    def now(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


class Client:
    def __init__(self, states, cancel_error=None):
        self.states = iter(states)
        self.cancel_error = cancel_error
        self.reads = []
        self.cancels = []

    def get_pipeline_job(self, **kwargs):
        self.reads.append(kwargs)
        assert kwargs["name"] == NAME and kwargs["retry"] is None
        assert 0 < kwargs["timeout"] <= 20
        state = next(self.states, "PIPELINE_STATE_RUNNING")
        if isinstance(state, Exception):
            raise state
        return SimpleNamespace(state=SimpleNamespace(name=state))

    def cancel_pipeline_job(self, **kwargs):
        self.cancels.append(kwargs)
        if self.cancel_error:
            raise self.cancel_error


def run(client, seconds=40):
    clock = Clock()
    job = SimpleNamespace(api_client=client, resource_name=NAME)
    return wait_for_pipeline(job, seconds, clock=clock.now, sleep=clock.sleep)


@pytest.mark.parametrize("error", [DeadlineExceeded("transient"), ServiceUnavailable("transient")])
def test_transient_observation_repolls_the_same_job_until_success(error):
    client = Client([error, "PIPELINE_STATE_RUNNING", "PIPELINE_STATE_SUCCEEDED"])
    assert run(client) == "PIPELINE_STATE_SUCCEEDED"
    assert len(client.reads) == 3 and client.cancels == []
    assert client.reads[-1]["timeout"] == 10


@pytest.mark.parametrize("state", ["PIPELINE_STATE_FAILED", "PIPELINE_STATE_CANCELLED"])
def test_terminal_unsuccessful_job_is_not_reported_as_success(state):
    client = Client([state])
    with pytest.raises(RuntimeError, match=state):
        run(client)
    assert len(client.reads) == 1 and client.cancels == []


def test_deadline_requests_exact_job_cancellation_but_never_claims_terminal_state():
    client = Client(["PIPELINE_STATE_CANCELLING"])
    with pytest.raises(TimeoutError, match="requested, not confirmed"):
        run(client, seconds=5)
    assert len(client.reads) == 1
    assert client.cancels == [{"name": NAME, "retry": None, "timeout": 20}]


def test_cancellation_denial_is_reported_without_claiming_a_request_was_accepted():
    client = Client([], cancel_error=PermissionDenied("synthetic denial"))
    with pytest.raises(PermissionDenied):
        run(client, seconds=5)
    assert len(client.cancels) == 1


def test_nontransient_observation_error_propagates_and_does_not_mutate_jobs():
    client = Client([PermissionDenied("synthetic denial")])
    with pytest.raises(PermissionDenied):
        run(client)
    assert client.cancels == []


@pytest.mark.parametrize(
    "args",
    [
        ["--wait-timeout-seconds", "60"],
        ["--wait", "--wait-timeout-seconds", "-1"],
        ["--wait", "--wait-timeout-seconds", "7201"],
    ],
)
def test_invalid_deadline_refused_before_cloud_initialization(args):
    with pytest.raises(SystemExit):
        parse_args(args)


def test_nonpositive_duration_is_rejected_before_any_rpc():
    client = Client([])
    with pytest.raises(ValueError):
        run(client, seconds=0)
    assert not client.reads and not client.cancels


def test_pinned_standard_launcher_does_not_enforce_max_wait_duration():
    from google_cloud_pipeline_components.container.v1.custom_job import remote_runner

    payload = {"job_spec": {"scheduling": {"strategy": "STANDARD", "max_wait_duration": "600s"}}}
    sent = []
    client = SimpleNamespace(create_custom_job=lambda **kw: sent.append(kw))
    remote_runner.create_custom_job_with_client(
        client, "projects/fixture/locations/us-central1", payload
    )
    assert sent[0]["custom_job"]["job_spec"]["scheduling"] == {"strategy": "STANDARD"}
