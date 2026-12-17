import asyncio
import json

import httpx

from healthops.assistant.vertex import VertexChatModel


def test_vertex_tool_call(monkeypatch):
    signature = {"google": {"thought_signature": "synthetic"}}

    def respond(request):
        assert request.url.host == "aiplatform.googleapis.com"
        assert (
            request.url.path
            == "/v1/projects/test-project/locations/global/endpoints/openapi/chat/completions"
        )
        assert request.headers["authorization"] == "Bearer test"
        assert json.loads(request.content)["model"] == "google/gemini-test"
        call = {
            "id": "a",
            "function": {"name": "availability", "arguments": "{}"},
            "extra_content": signature,
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"tool_calls": [call]}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            },
        )

    model = VertexChatModel(
        None,
        "google/gemini-test",
        project="test-project",
        location="global",
        prompt_version="test",
        transport=httpx.MockTransport(respond),
    )
    monkeypatch.setattr(model, "_auth_headers", lambda: {"authorization": "Bearer test"})
    turn = asyncio.run(model.complete([{"role": "user", "content": "test"}], []))
    assert turn.tool_calls[0].extra_content == signature
    assert (turn.prompt_tokens, turn.completion_tokens) == (12, 4)


def test_vertex_reuses_adc_across_turns_and_writer_but_not_headers(monkeypatch):
    from unittest.mock import Mock

    import google.auth
    import langchain_google_genai

    from healthops.timing import request_timing

    def apply(request, method, url, headers):
        assert headers == {}
        headers["authorization"] = "Bearer synthetic"

    credentials = Mock()
    credentials.before_request.side_effect = apply
    discover = Mock(return_value=(credentials, None))
    monkeypatch.setattr(google.auth, "default", discover)
    langchain = Mock()
    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", langchain)

    def make(project):
        return VertexChatModel(
            None, "google/gemini-test", project=project, location="global", prompt_version="test"
        )

    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/fixture/auth-source-1")
    router, writer = make("scope-test"), make("scope-test")
    with request_timing() as timing:
        for adapter in (router, writer):
            headers = asyncio.run(adapter.request_headers())
            headers["private"] = "must not persist"
    assert [s.stage for s in timing.spans] == ["vertex_auth", "vertex_auth"]
    assert discover.call_count == 1 and credentials.before_request.call_count == 2
    asyncio.run(router.langchain_model(max_tokens=384))
    assert langchain.call_args.kwargs["credentials"] is credentials
    asyncio.run(make("another-test-project").request_headers())
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/fixture/auth-source-2")
    asyncio.run(make("scope-test").request_headers())
    assert discover.call_count == 3
