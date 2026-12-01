"""Vertex Gemini through Google's OpenAI-compatible endpoint and short-lived ADC tokens."""

import asyncio
import re
from threading import Lock

import google.auth
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request

from healthops.assistant.model import ModelError, OpenAICompatibleChatModel


class VertexChatModel(OpenAICompatibleChatModel):
    def __init__(self, base_url, model, *, project, location, **kwargs):
        if not re.fullmatch(r"[a-zA-Z0-9-]+", project):
            raise ValueError("Invalid Vertex project")
        if not model.startswith("google/gemini-"):
            raise ValueError("Vertex model must start with google/gemini-")
        host = "aiplatform.googleapis.com"
        if location != "global":
            host = f"{location}-{host}"
        endpoint = f"https://{host}/v1/projects/{project}/locations/{location}/endpoints/openapi"
        super().__init__(endpoint, model, **kwargs)
        self._completion_url = f"{endpoint}/chat/completions"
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
