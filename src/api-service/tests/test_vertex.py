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
