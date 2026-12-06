"""Vertex AI through Google's OpenAI-compatible endpoint and short-lived ADC tokens.

The endpoint serves Gemini (``google/gemini-...``) and Model Garden models offered as a
managed API (``<publisher>/<model>``, for example an open-weight model). Both use the same
request shape, structured-output subset and authentication.
"""

import asyncio
import re
from threading import Lock

import google.auth
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request

from healthops.assistant.model import ModelCapabilities, ModelError, OpenAICompatibleChatModel


class VertexChatModel(OpenAICompatibleChatModel):
    def __init__(self, base_url, model, *, project, location, thinking=None, **kwargs):
        if not re.fullmatch(r"[a-zA-Z0-9-]+", project):
            raise ValueError("Invalid Vertex project")
        if not re.fullmatch(r"[a-z0-9-]+/[A-Za-z0-9._-]+", model):
            raise ValueError("Vertex model must be <publisher>/<model>, e.g. google/gemini-...")
        host = "aiplatform.googleapis.com"
        if location != "global":
            host = f"{location}-{host}"
        endpoint = f"https://{host}/v1/projects/{project}/locations/{location}/endpoints/openapi"
        if thinking:
            raise ValueError(
                "Vertex models use their default reasoning; set thinking false or unset"
            )
        # Verified on Gemini 3.5 Flash: "minimal" removes reasoning tokens ("none" is ignored).
        self._reasoning_effort = "minimal" if thinking is False else None
        if self._reasoning_effort:
            kwargs["extra_body"] = kwargs.get("extra_body", {}) | {
                "reasoning_effort": self._reasoning_effort
            }
        super().__init__(endpoint, model, **kwargs)
        self.info.thinking = thinking
        self._api_base = endpoint
        self._completion_url = f"{endpoint}/chat/completions"
        self._project = project
        self._location = location
        # Gemini honours tool_choice="required"; Model Garden models are not assumed to
        # (gpt-oss-120b, for one, rejects it) and get automatic tool choice.
        self.capabilities = ModelCapabilities(
            required_tool_choice=model.startswith("google/gemini-"), schema_subset=True
        )
        self._credentials = None
        self._lock = Lock()

    def _auth_headers(self):
        headers = {}
        try:
            with self._lock:
                if self._credentials is None:
                    self._credentials, _ = google.auth.default(
                        scopes=["https://www.googleapis.com/auth/cloud-platform"]
                    )
                self._credentials.before_request(Request(), "POST", self._completion_url, headers)
        except GoogleAuthError as exc:
            raise ModelError("Vertex application default credentials unavailable") from exc
        return headers

    async def request_headers(self):
        return await asyncio.to_thread(self._auth_headers)

    async def langchain_model(self, *, max_tokens: int):
        if not self._model.startswith("google/gemini-"):
            # Model Garden models: the OpenAI-compatible endpoint with a fresh bearer token.
            return await super().langchain_model(max_tokens=max_tokens)
        # Gemini through Google's own integration, which keeps thought signatures intact.
        from langchain_google_genai import ChatGoogleGenerativeAI

        effort = {"reasoning_effort": self._reasoning_effort} if self._reasoning_effort else {}
        return ChatGoogleGenerativeAI(
            model=self._model.removeprefix("google/"),
            vertexai=True,
            project=self._project,
            location=self._location,
            max_tokens=max_tokens,
            max_retries=0,
            **effort,
        )
