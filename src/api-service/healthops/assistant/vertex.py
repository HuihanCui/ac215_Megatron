"""Vertex AI through Google's OpenAI-compatible endpoint and short-lived ADC tokens.

The endpoint serves Gemini (``google/gemini-...``) and Model Garden models offered as a
managed API (``<publisher>/<model>``, for example an open-weight model). Both use the same
request shape, structured-output subset and authentication.
"""

import asyncio
import os
import re
from functools import lru_cache
from threading import Lock

import google.auth
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request

from healthops.assistant.model import ModelCapabilities, ModelError, OpenAICompatibleChatModel
from healthops.timing import span


class _ApplicationIdentity:
    """Share ADC discovery and refresh within a worker, never request headers or model data."""

    def __init__(self):
        self.credentials = None
        self.lock = Lock()

    def headers(self, url):
        headers = {}
        with self.lock:
            if self.credentials is None:
                self.credentials, _ = google.auth.default(
                    scopes=["https://www.googleapis.com/auth/cloud-platform"]
                )
            # The auth library refreshes expiring credentials and applies fresh headers.
            self.credentials.before_request(Request(), "POST", url, headers)
        return headers


@lru_cache(maxsize=8)
def _application_identity(pid, project, adc_path, cloud_config):
    # Application credentials belong to the service process, not an end-user account.
    # Do not share an inherited lock across workers or pool different credential sources.
    return _ApplicationIdentity()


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
        self._identity = _application_identity(
            os.getpid(),
            project,
            os.getenv("GOOGLE_APPLICATION_CREDENTIALS"),
            os.getenv("CLOUDSDK_CONFIG"),
        )

    def _auth_headers(self):
        try:
            return self._identity.headers(self._completion_url)
        except GoogleAuthError as exc:
            raise ModelError("Vertex application default credentials unavailable") from exc

    async def request_headers(self):
        with span("vertex_auth"):
            return await asyncio.to_thread(self._auth_headers)

    async def langchain_model(self, *, max_tokens: int):
        if not self._model.startswith("google/gemini-"):
            # Model Garden models: the OpenAI-compatible endpoint with a fresh bearer token.
            return await super().langchain_model(max_tokens=max_tokens)
        # Gemini through Google's own integration, which keeps thought signatures intact.
        from langchain_google_genai import ChatGoogleGenerativeAI

        effort = {"reasoning_effort": self._reasoning_effort} if self._reasoning_effort else {}
        # Routing already authenticated in the normal path. Avoid repeating discovery
        # and a second cold token exchange inside the Deep Agents deadline.
        if self._identity.credentials is not None:
            effort["credentials"] = self._identity.credentials
        return ChatGoogleGenerativeAI(
            model=self._model.removeprefix("google/"),
            vertexai=True,
            project=self._project,
            location=self._location,
            max_tokens=max_tokens,
            max_retries=0,
            **effort,
        )
