"""The endpoint check command with the model replaced by a scripted answer."""

import json

from fakes import CONFIGS, scripted_llm, scripted_schedule

from synthesizer import check_endpoint
from synthesizer.context import LLMClient


def test_check_endpoint_needs_a_url_and_reports_a_bad_probe(monkeypatch, capsys):
    monkeypatch.setenv("CONFIG_DIR", str(CONFIGS))
    monkeypatch.delenv("CONTEXT_LLM_BASE_URL", raising=False)
    assert check_endpoint.main([]) == 2
    monkeypatch.setenv("CONTEXT_LLM_BASE_URL", "http://llm.test")
    monkeypatch.setattr(LLMClient, "unavailable_reason", lambda self: "model x is not served")
    assert check_endpoint.main([]) == 1
    assert "not served" in capsys.readouterr().err


def test_check_endpoint_times_a_concurrent_sample(monkeypatch, capsys):
    monkeypatch.setenv("CONFIG_DIR", str(CONFIGS))
    requests = scripted_llm(monkeypatch)
    monkeypatch.setenv("CONTEXT_LLM_CONCURRENCY", "4")
    assert check_endpoint.main(["--sample", "6", "--users", "600"]) == 0
    out = capsys.readouterr().out
    assert "endpoint ok" in out and "one schedule" in out and "6 ok, 0 failed" in out
    assert "with 4 workers" in out and "for 600 users" in out
    assert len(requests) == 7  # one schedule + six distinct sample prompts, nothing cached twice
    assert len({user for _, user, _ in requests}) == 7

    def broken(system, user, schema):
        return (
            json.dumps({"events": "no"})
            if "age 21" in user
            else scripted_schedule(system, user, schema)
        )

    scripted_llm(monkeypatch, broken)
    assert check_endpoint.main(["--sample", "3"]) == 1
    assert "sample-1: no valid schedule after 5 attempts" in capsys.readouterr().out


def test_check_endpoint_finds_the_repository_configs_without_config_dir(monkeypatch, capsys):
    """On a laptop CONFIG_DIR is unset and /configs does not exist (observed 2026-11-28)."""
    monkeypatch.delenv("CONFIG_DIR", raising=False)
    scripted_llm(monkeypatch)
    assert check_endpoint.main([]) == 0
    assert "one schedule" in capsys.readouterr().out
