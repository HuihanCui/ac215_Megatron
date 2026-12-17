"""The assistant does not depend on one model provider.

Backends are named only in ``assistant/providers.py`` and the adapters. Behaviour follows the
adapters' declared ``ModelCapabilities`` and one setting, ``structured_routing``; the Deep
Agents analysis runs on whatever LangChain model the configured adapter builds.
"""

import asyncio
import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
from test_assistant_routing import decision

import healthops
from healthops.assistant import conditional, providers
from healthops.assistant.model import (
    ModelCapabilities,
    ModelError,
    ModelTurn,
    OllamaChatModel,
    OpenAICompatibleChatModel,
    ScriptedChatModel,
    capabilities,
    openapi_subset,
    parse_chat_completion,
)
from healthops.assistant.routing import route, router_tool_schema
from healthops.assistant.time_semantics import resolve
from healthops.assistant.vertex import VertexChatModel
from healthops.config import Settings

OLLAMA = "http://ollama.test:11434"


def settings(**overrides):
    return Settings(_env_file=None, data_mode="synthetic", **overrides)


@pytest.mark.parametrize(
    "overrides, expected",
    [
        (dict(assistant_model_backend="vertex", vertex_project="p"), True),
        (dict(assistant_model_backend="ollama", assistant_model_base_url=OLLAMA), False),
        (
            dict(
                assistant_model_backend="ollama",
                assistant_model_base_url=OLLAMA,
                assistant_structured_routing=True,
            ),
            True,
        ),
        (
            dict(
                assistant_model_backend="vertex",
                vertex_project="p",
                assistant_structured_routing=False,
            ),
            False,
        ),
        (dict(assistant_model_backend="ollama"), False),  # no endpoint, so no assistant at all
    ],
)
def test_structured_routing_is_one_setting_with_a_provider_default(overrides, expected):
    assert providers.structured_routing(settings(**overrides)) is expected


def test_hosted_providers_serve_synthetic_data_only():
    personal = Settings(_env_file=None, data_mode="personal", vertex_project="p")
    with pytest.raises(ValueError, match="synthetic data only"):
        providers.adapter(personal, "vertex")
    assert providers.adapter(personal, "ollama") is OllamaChatModel  # a local server is allowed


def test_vertex_serves_gemini_and_model_garden_models():
    def declared(name):
        model = VertexChatModel(None, name, project="p", location="global", prompt_version="t")
        return capabilities(model)

    gemini = declared("google/gemini-3.5-flash-lite")
    assert gemini == ModelCapabilities(required_tool_choice=True, schema_subset=True)
    # gpt-oss-120b on Vertex rejects tool_choice="required", so it is not requested.
    garden = declared("openai/gpt-oss-120b-maas")
    assert garden == ModelCapabilities(required_tool_choice=False, schema_subset=True)
    with pytest.raises(ValueError, match="publisher"):
        VertexChatModel(
            None, "gemini-no-publisher", project="p", location="global", prompt_version="t"
        )
    # Test doubles and adapters that declare nothing get no special treatment.
    assert capabilities(ScriptedChatModel([])) == ModelCapabilities()


class Recording(ScriptedChatModel):
    """A scripted router model that records the options and schema it was called with."""

    def __init__(self, turns, declared=None):
        super().__init__(turns)
        if declared is not None:
            self.capabilities = declared
        self.options = None

    async def complete(self, messages, tools, **options):
        self.options = options
        return await super().complete(messages, tools)


QUESTION = [{"role": "user", "content": "What is the weather like in Boston?"}]
TODAY = resolve("UTC", date(2026, 11, 25))


def routed(model, structured):
    asyncio.run(route(model, QUESTION, TODAY, structured=structured))
    ((messages, tools),) = model.requests
    return messages[0]["content"], json.dumps(tools[0]["function"]["parameters"])


def test_router_follows_capabilities_and_the_structured_flag_not_model_names():
    declared = ModelCapabilities(required_tool_choice=True, schema_subset=True)
    capable = Recording([decision("unsupported")], declared)
    prompt, schema = routed(capable, structured=True)
    assert capable.options == {"require_tool": True}
    assert "anyOf" not in schema  # the subset every structured-output endpoint accepts
    assert "Descriptive associations between sleep duration and HRV" in prompt

    plain = Recording([decision("unsupported")])
    prompt, schema = routed(plain, structured=False)
    assert plain.options == {}
    assert "anyOf" in schema  # full schema; Pydantic still validates the arguments
    assert "Descriptive associations" not in prompt


def test_the_schema_subset_keeps_types_enums_and_requirements():
    full = router_tool_schema()["function"]["parameters"]
    subset = openapi_subset(full)
    assert set(subset["properties"]) == set(full["properties"])
    assert subset["required"] == full["required"]
    assert "anyOf" not in json.dumps(subset)


def test_ollama_accepts_a_required_tool_but_cannot_force_one():
    seen = []

    def respond(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "ok"}})

    model = OllamaChatModel(
        OLLAMA, "qwen3:8b", prompt_version="t", transport=httpx.MockTransport(respond)
    )
    turn = asyncio.run(model.complete([{"role": "user", "content": "hi"}], [], require_tool=True))
    assert turn.text == "ok"
    assert "tool_choice" not in seen[0]
    assert capabilities(model).required_tool_choice is False


def test_each_adapter_builds_the_agent_model(monkeypatch):
    import langchain_google_genai
    from langchain_ollama import ChatOllama
    from langchain_openai import ChatOpenAI

    gemini_kwargs = {}
    monkeypatch.setattr(
        langchain_google_genai, "ChatGoogleGenerativeAI", lambda **kw: gemini_kwargs.update(kw)
    )
    gemini = VertexChatModel(
        None, "google/gemini-3.5-flash-lite", project="p", location="global", prompt_version="t"
    )
    garden = VertexChatModel(
        None,
        "openai/gpt-oss-120b-maas",
        project="p",
        location="us-central1",
        prompt_version="t",
    )
    monkeypatch.setattr(garden, "_auth_headers", lambda: {"authorization": "Bearer synthetic"})
    local = OllamaChatModel(OLLAMA, "qwen3:8b", prompt_version="t", thinking=False)
    server = OpenAICompatibleChatModel("http://vllm.test:8000", "Qwen/Qwen3-8B", prompt_version="t")

    async def build(model):
        return await conditional.agent_model(model, max_tokens=384)

    asyncio.run(build(gemini))
    assert gemini_kwargs == dict(
        model="gemini-3.5-flash-lite",
        vertexai=True,
        project="p",
        location="global",
        max_tokens=384,
        max_retries=0,
    )
    hosted = asyncio.run(build(garden))
    assert isinstance(hosted, ChatOpenAI)
    assert hosted.openai_api_base == (
        "https://us-central1-aiplatform.googleapis.com/v1/projects/p/locations/us-central1"
        "/endpoints/openapi"
    )
    assert hosted.default_headers == {"authorization": "Bearer synthetic"}
    assert hosted.model_name == "openai/gpt-oss-120b-maas"
    ollama = asyncio.run(build(local))
    assert isinstance(ollama, ChatOllama)
    assert (ollama.base_url, ollama.reasoning, ollama.num_predict) == (OLLAMA, False, 384)
    vllm = asyncio.run(build(server))
    assert isinstance(vllm, ChatOpenAI) and vllm.openai_api_base == "http://vllm.test:8000/v1"
    with pytest.raises(ModelError, match="cannot run the analysis agent"):
        asyncio.run(build(ScriptedChatModel([ModelTurn()])))


def test_provider_names_appear_only_in_the_registry_and_adapters():
    root = Path(healthops.__file__).parent
    allowed = {"assistant/providers.py", "assistant/vertex.py", "config.py"}
    name_checks = re.compile(
        r"google/gemini|VertexChatModel|ChatGoogleGenerativeAI|[!=]= \"vertex\"|\"vertex\" in"
    )
    offenders = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if str(path.relative_to(root)) not in allowed and name_checks.search(path.read_text())
    ]
    assert offenders == []


def completion(usage):
    payload = {"choices": [{"message": {"content": "ok"}}], "usage": usage}
    return parse_chat_completion(payload).completion_tokens


def test_reasoning_tokens_count_as_output_under_either_usage_convention():
    # Vertex for Gemini: reasoning outside completion_tokens, inside total_tokens.
    assert (
        completion(
            {
                "prompt_tokens": 3269,
                "completion_tokens": 71,
                "total_tokens": 3968,
                "completion_tokens_details": {"reasoning_tokens": 628},
            }
        )
        == 699
    )
    # OpenAI convention (and gpt-oss on Vertex): completion_tokens already includes reasoning.
    assert (
        completion({"prompt_tokens": 2993, "completion_tokens": 206, "total_tokens": 3199}) == 206
    )
    assert completion({"prompt_tokens": 12, "completion_tokens": 4}) == 4  # no total reported


def test_vertex_thinking_off_sends_minimal_reasoning_to_both_paths(monkeypatch):
    import langchain_google_genai

    seen, gemini_kwargs = [], {}

    def respond(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    model = VertexChatModel(
        None,
        "google/gemini-3.5-flash",
        project="p",
        location="global",
        prompt_version="t",
        thinking=False,
        transport=httpx.MockTransport(respond),
    )
    monkeypatch.setattr(model, "_auth_headers", lambda: {"authorization": "Bearer synthetic"})
    asyncio.run(model.complete([{"role": "user", "content": "hi"}], []))
    assert seen[0]["reasoning_effort"] == "minimal" and model.info.thinking is False
    monkeypatch.setattr(
        langchain_google_genai, "ChatGoogleGenerativeAI", lambda **kw: gemini_kwargs.update(kw)
    )
    asyncio.run(model.langchain_model(max_tokens=384))
    assert gemini_kwargs["reasoning_effort"] == "minimal"
    with pytest.raises(ValueError, match="default reasoning"):
        VertexChatModel(
            None,
            "google/gemini-3.5-flash",
            project="p",
            location="global",
            prompt_version="t",
            thinking=True,
        )


def test_device_plan_only_for_structured_hosted_gemini_synthetic_data():
    config = settings(
        assistant_model_backend="vertex",
        assistant_model_name="google/gemini-test",
        vertex_project="p",
    )
    assert providers.deterministic_reconciliation(config)
    for changes in (
        {"assistant_structured_routing": False},
        {"assistant_model_name": "openai/gpt-oss-120b-maas"},
        {"assistant_model_backend": "ollama", "assistant_structured_routing": True},
        {"data_mode": "personal"},
    ):
        assert not providers.deterministic_reconciliation(config.model_copy(update=changes))
