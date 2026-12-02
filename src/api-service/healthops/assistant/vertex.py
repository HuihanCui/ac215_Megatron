"""Vertex Gemini through Google's OpenAI-compatible endpoint and short-lived ADC tokens."""

import asyncio
import re
from threading import Lock

import google.auth
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request

from healthops.assistant.model import ModelError, OpenAICompatibleChatModel


def vertex_parameters(schema):
    # Vertex constrained decoding accepts a subset of JSON Schema. Pydantic enforces
    # the full contract on the resulting arguments before the database is touched.
    if "anyOf" in schema:
        # Optional router fields may be omitted. Expose their concrete type when supplied.
        (concrete,) = (item for item in schema["anyOf"] if item.get("type") != "null")
        return vertex_parameters(concrete)
    parameters = {k: schema[k] for k in ("type", "enum", "description", "required") if k in schema}
    if "properties" in schema:
        parameters["properties"] = {
            name: vertex_parameters(field) for name, field in schema["properties"].items()
        }
    if "items" in schema:
        parameters["items"] = vertex_parameters(schema["items"])
    return parameters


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
