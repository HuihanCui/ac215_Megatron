"""vLLM protocol and factory contracts; no GPU or network required."""

import asyncio
import json

import httpx
import pytest

from healthops.assistant.model import OllamaChatModel, VLLMChatModel
from healthops.config import Settings
from healthops.main import build_assistant
from healthops.timing import model_call, request_timing


def test_vllm_tool_call_thinking_and_server_metrics_reach_shared_report():
    def handler(request):
        body = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["tool_choice"] == "auto"
        assert body["tools"][0]["function"]["name"] == "daily_summary"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "synthetic-call",
                                    "function": {
                                        "name": "daily_summary",
                                        "arguments": '{"metric":"steps"}',
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 10},
                "metrics": {
                    "queue_time_ms": 2,
                    "time_to_first_token_ms": 40,
                    "generation_time_ms": 90,
                    "mean_itl_ms": 10,
                },
            },
        )

    model = VLLMChatModel(
        "http://model.test",
        "Qwen/Qwen3-8B",
        prompt_version="test",
        thinking=False,
        transport=httpx.MockTransport(handler),
    )

    async def run():
        with request_timing() as recorder:
            turn = await model_call(
                model,
                [{"role": "user", "content": "Synthetic steps"}],
                [{"type": "function", "function": {"name": "daily_summary"}}],
                "router",
            )
            return turn, recorder.report()

    turn, report = asyncio.run(run())
    assert turn.tool_calls[0].id == "synthetic-call"
    item = report.spans[0]
    assert (item.queue_ms, item.time_to_first_token_ms, item.generation_ms, item.mean_itl_ms) == (
        2,
        40,
        90,
        10,
    )
    assert item.duration_ms >= 0 and item.prompt_tokens == 100
    assert item.prompt_eval_ms is None and item.load_ms is None
    assert model.info.thinking is False


@pytest.mark.parametrize("value", [None, True, -1, float("inf"), float("nan"), "42", 90_000_000])
def test_invalid_server_metrics_are_omitted(value):
    model = VLLMChatModel("http://model.test", "test", prompt_version="test")
    turn = model.parse_response(
        {
            "choices": [{"message": {"content": "Synthetic answer"}}],
            "metrics": {"queue_time_ms": value},
        }
    )
    assert turn.server_timings == {}


@pytest.mark.parametrize("metrics", [None, [], {}])
def test_missing_metrics_do_not_invent_prefill_or_fail_answer(metrics):
    model = VLLMChatModel("http://model.test", "test", prompt_version="test")
    turn = model.parse_response(
        {"choices": [{"message": {"content": "Synthetic answer"}}], "metrics": metrics}
    )
    assert turn.text == "Synthetic answer" and turn.server_timings == {}


def test_factory_keeps_writer_on_separate_backend_and_endpoint():
    settings = Settings(
        assistant_model_base_url="http://vllm.test:8000",
        assistant_model_backend="vllm",
        assistant_thinking=False,
        assistant_writer_model_name="synthetic-writer",
        assistant_writer_model_base_url="http://ollama.test:11434",
        assistant_writer_model_backend="ollama",
    )
    assistant = build_assistant(settings, None, None)
    assert isinstance(assistant.model, VLLMChatModel)
    assert isinstance(assistant.writer_model, OllamaChatModel)
    assert assistant.writer_model.info.endpoint_host == "ollama.test"
    assert assistant.model.info.endpoint_host == "vllm.test"


def test_factory_rejects_unknown_writer_backend():
    settings = Settings(
        assistant_model_base_url="http://model.test",
        assistant_writer_model_name="test",
        assistant_writer_model_backend="misspelled",
    )
    with pytest.raises(ValueError, match="unknown assistant_writer_model_backend"):
        build_assistant(settings, None, None)


def test_shared_vllm_for_router_writer_and_editor():
    settings = Settings(
        _env_file=None,
        assistant_model_base_url="http://vllm.test:8000",
        assistant_model_backend="vllm",
        assistant_model_name="Qwen/Qwen3-8B",
        assistant_writer_model_name="healthops-writer-focused16-step32-bf16",
        assistant_narrative_enabled=True,
        assistant_thinking=False,
    )
    assistant = build_assistant(settings, None, None)
    assert isinstance(assistant.model, VLLMChatModel)
    assert isinstance(assistant.writer_model, VLLMChatModel)
    assert settings.assistant_narrative_enabled
    assert settings.knowledge_embedding_url is None
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body["model"])
        assert body["chat_template_kwargs"]["enable_thinking"] is False
        assert request.url.host == "vllm.test"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Synthetic answer"}}],
                "metrics": {
                    "queue_time_ms": 3,
                    "time_to_first_token_ms": 10,
                    "generation_time_ms": 20,
                },
            },
        )

    assistant.model._transport = httpx.MockTransport(handler)
    assistant.writer_model._transport = httpx.MockTransport(handler)

    async def run():
        with request_timing() as recorder:
            for role, model in [
                ("router", assistant.model),
                ("writer", assistant.writer_model),
                ("editor", assistant.writer_model),
            ]:
                await model_call(model, [{"role": "user", "content": "Synthetic steps"}], [], role)
            return recorder.report()

    report = asyncio.run(run())
    assert seen == [
        "Qwen/Qwen3-8B",
        "healthops-writer-focused16-step32-bf16",
        "healthops-writer-focused16-step32-bf16",
    ]
    assert len(report.spans) == 3
    assert all(span.queue_ms == 3 and span.generation_ms == 20 for span in report.spans)


@pytest.mark.parametrize("backend", ["vllm", "openai_compatible", "ollama"])
def test_embeddings_never_assume_vllm_supports_ollama_protocol(backend):
    settings = Settings(
        _env_file=None, assistant_model_backend=backend, assistant_model_base_url="http://chat.test"
    )
    assert settings.knowledge_embedding_url == ("http://chat.test" if backend == "ollama" else None)
    settings.knowledge_embedding_base_url = "http://embed.test"
    assert settings.knowledge_embedding_url == "http://embed.test"
