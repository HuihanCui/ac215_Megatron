"""Timing isolation, failure accounting and backend telemetry without health content."""

import asyncio
import json

import httpx
import pytest

from healthops.assistant.model import ModelTurn, ScriptedChatModel, parse_ollama_chat
from healthops.timing import current, model_call, request_timing, span


def test_concurrent_requests_have_isolated_spans_and_no_prompt_content():
    async def request(stage):
        with request_timing() as recorder:
            with span(stage):
                await asyncio.sleep(0.001)
            await model_call(
                ScriptedChatModel([ModelTurn(text="private synthetic answer")]),
                [{"role": "user", "content": "private synthetic question"}],
                [],
                "writer",
            )
            return recorder.report()

    async def run():
        return await asyncio.gather(request("first"), request("second"))

    first, second = asyncio.run(run())
    assert first.request_id != second.request_id
    assert [s.stage for s in first.spans] == ["first", "writer"]
    assert [s.stage for s in second.spans] == ["second", "writer"]
    assert first.total_ms >= sum(s.duration_ms for s in first.spans) - 0.01
    assert "private" not in first.model_dump_json()
    assert current.get() is None


def test_cancelled_model_call_retains_elapsed_time_and_resets_context():
    class SlowModel(ScriptedChatModel):
        async def complete(self, messages, tools):
            await asyncio.sleep(10)

    async def run():
        with request_timing() as recorder:
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.01):
                    await model_call(SlowModel([]), [], [], "router")
            return recorder.report()

    report = asyncio.run(run())
    assert report.spans[0].outcome == "cancelled"
    assert report.spans[0].duration_ms > 0
    assert current.get() is None


def test_conditional_deadline_is_distinct_from_cancellation_and_other_failures():
    from unittest.mock import Mock

    from healthops.assistant.conditional import AnalysisTools

    async def slow_model(request):
        await asyncio.sleep(1)

    async def run():
        with request_timing() as recorder:
            with pytest.raises(TimeoutError), span("conditional_agent"):
                async with asyncio.timeout(0):
                    await AnalysisTools(set()).awrap_model_call(Mock(tools=[]), slow_model)
            with pytest.raises(ValueError), span("conditional_agent"):
                raise ValueError("private synthetic data")
            return recorder.report()

    report = asyncio.run(run())
    assert [(s.stage, s.outcome) for s in report.spans] == [
        ("conditional_model", "cancelled"),
        ("conditional_agent", "timeout"),
        ("conditional_agent", "error"),
    ]
    assert "private" not in report.model_dump_json()


def test_adapter_timeout_uses_explicit_cause_without_recording_exception_text():
    with request_timing() as recorder:
        with pytest.raises(RuntimeError), span("router"):
            raise RuntimeError("private") from httpx.ReadTimeout("private")
        report = recorder.report()
    assert report.spans[0].outcome == "timeout"
    assert "private" not in report.model_dump_json()


def test_ollama_nanoseconds_are_converted_without_inventing_missing_metrics():
    turn = parse_ollama_chat(
        {
            "message": {"content": "synthetic"},
            "prompt_eval_count": 12,
            "eval_count": 4,
            "total_duration": 100_000_000,
            "load_duration": 20_000_000,
            "prompt_eval_duration": 30_000_000,
            "eval_duration": 40_000_000,
            "unknown_sensitive_field": "not copied",
        }
    )
    assert turn.server_timings == {
        "model_total_ms": 100,
        "load_ms": 20,
        "prompt_eval_ms": 30,
        "generation_ms": 40,
    }
    with request_timing() as recorder:
        asyncio.run(model_call(ScriptedChatModel([turn]), [], [], "writer"))
        item = recorder.report().spans[0]
    assert item.prompt_tokens == 12 and item.completion_tokens == 4
    assert item.load_ms == 20
    assert "sensitive" not in json.dumps(item.model_dump())
    assert parse_ollama_chat({"message": {"content": "ok"}}).server_timings == {}
