"""Bound submission-side waiting; cancellation requests are not proof that billing stopped."""

import time

from google.api_core.exceptions import DeadlineExceeded, ServiceUnavailable

TERMINAL = {"PIPELINE_STATE_SUCCEEDED", "PIPELINE_STATE_FAILED", "PIPELINE_STATE_CANCELLED"}


def wait_for_pipeline(job, seconds, *, clock=time.monotonic, sleep=time.sleep):
    """Poll this exact submitted job with bounded RPCs, requesting cancellation on expiry."""
    if seconds <= 0:
        raise ValueError("A positive wait duration is required")
    deadline = clock() + seconds
    client = job.api_client
    while (remaining := deadline - clock()) > 0:
        try:
            result = client.get_pipeline_job(
                name=job.resource_name, retry=None, timeout=min(20, remaining)
            )
        except (DeadlineExceeded, ServiceUnavailable):
            # A failed observation is not terminal and never causes a replacement job.
            pass
        else:
            state = getattr(result.state, "name", result.state)
            if state in TERMINAL:
                if state != "PIPELINE_STATE_SUCCEEDED":
                    raise RuntimeError(f"Pipeline ended in {state}")
                return state
        remaining = deadline - clock()
        if remaining > 0:
            sleep(min(15, remaining))
    # Only the exact submitted resource can be cancelled; no project-wide job listing.
    # A cancellation RPC error must propagate instead of pretending the request succeeded.
    client.cancel_pipeline_job(name=job.resource_name, retry=None, timeout=20)
    raise TimeoutError(
        "Pipeline wait deadline exceeded; cancellation requested, not confirmed. "
        "Verify the pipeline and its child CustomJobs are terminal before claiming cleanup."
    )
