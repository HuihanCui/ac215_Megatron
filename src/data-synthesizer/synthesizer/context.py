"""LLM-generated life-event context: one personal event schedule per user.

The LLM only writes semi-structured events (stress, workout, travel, illness, fatigue);
measurements are produced by the statistical generator. Requests use the same two backends as
the API's assistant (healthops/assistant/model.py): Ollama's native /api/chat with reasoning
control, or an OpenAI-compatible /v1/chat/completions endpoint.

Every response is cached by a hash of (model, system, user, schema) in llm_cache.jsonl inside
the output version, so a rerun of the same version, or a new version that reuses the cache
(llm.reuse_cache_from), reproduces the same context without calling the model. Schedules are
requested from a thread pool (`schedule_users`); the cache is shared under a lock. The cache
file is opened once and kept open (one append per answer, fsync every `CACHE_SYNC_EVERY`
answers): on a Cloud Storage mount every close re-uploads the whole file, so one open/close per
answer would upload the growing cache tens of thousands of times.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np

log = logging.getLogger("context")

FIELDS = ("stress", "workout", "travel", "illness", "subjective_fatigue")
CACHE_SYNC_EVERY = 500  # answers between two fsyncs of the cache file
MAX_START_DAY = 365  # schema bound on start_day; the real bound (n_days) is checked in code


class ContextError(ValueError):
    """An LLM answer that does not match the event schema, or no answer at all."""


class LLMClient:
    def __init__(
        self,
        base_url: str,
        cfg: dict,
        cache: dict[str, str],
        cache_file: Path,
        replay_only: bool = False,
        api_key: str | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.cfg = cfg
        self.cache = cache
        self.cache_file = cache_file
        # True when the model is offline: cached answers are replayed, anything else fails.
        self.replay_only = replay_only
        # Bearer token for a protected endpoint (vLLM --api-key); never written to the cache.
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._lock = threading.Lock()
        self._stream = None  # the cache file, opened for append on the first new answer
        self._unsynced = 0

    def close(self) -> None:
        """Flush and close the cache file (safe to call more than once)."""
        with self._lock:
            if self._stream is not None:
                self._sync()
                self._stream.close()
                self._stream = None

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def _sync(self) -> None:
        self._stream.flush()
        os.fsync(self._stream.fileno())
        self._unsynced = 0

    def _remember(self, key: str, response: str) -> None:
        """Called under the lock: add an answer to the dict and append it to the file."""
        self.cache[key] = response
        if self._stream is None:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self._stream = self.cache_file.open("a")
        self._stream.write(json.dumps({"key": key, "response": response}) + "\n")
        self._stream.flush()
        self._unsynced += 1
        if self._unsynced >= CACHE_SYNC_EVERY:
            self._sync()

    def unavailable_reason(self) -> str | None:
        """None when the model can be called; otherwise why not (checked once, before use)."""
        model, timeout = self.cfg["model"], self.cfg.get("probe_timeout_seconds", 10)
        try:
            if self.cfg["backend"] == "ollama":
                response = httpx.get(f"{self.base_url}/api/tags", timeout=timeout)
                response.raise_for_status()
                names = {m.get("name") for m in response.json().get("models", [])}
                if model not in names and f"{model}:latest" not in names:
                    return f"model {model} is not pulled on {self.base_url} (ollama pull {model})"
            else:
                response = httpx.get(
                    f"{self.base_url}/v1/models", headers=self.headers, timeout=timeout
                )
                response.raise_for_status()
                names = {m.get("id") for m in response.json().get("data", [])}
                if model not in names:
                    return f"model {model} is not served at {self.base_url} (served: {names})"
        except httpx.HTTPStatusError as exc:
            hint = " (check CONTEXT_LLM_API_KEY)" if exc.response.status_code in (401, 403) else ""
            return f"{self.base_url} answered HTTP {exc.response.status_code}{hint}"
        except (httpx.HTTPError, ValueError) as exc:
            return f"{self.base_url} is unreachable ({type(exc).__name__})"
        return None

    def complete_json(self, system: str, user: str, schema: dict | None = None) -> dict:
        """One JSON answer. With a schema, the backend constrains generation to it (valid JSON,
        enum values only); the answer is still validated by the caller."""
        key = hashlib.sha256(
            json.dumps([self.cfg["model"], system, user, schema], sort_keys=True).encode()
        ).hexdigest()
        with self._lock:
            response = self.cache.get(key)
        if response is None:
            if self.replay_only:
                raise ContextError("answer not cached and the model is offline")
            response = self._request(system, user, schema)
            with self._lock:
                self._remember(key, response)
        try:
            return json.loads(response)
        except ValueError as exc:
            raise ContextError("response is not JSON") from exc

    def _request(self, system: str, user: str, schema: dict | None) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        cfg = self.cfg
        if cfg["backend"] == "ollama":
            url = f"{self.base_url}/api/chat"
            body = {
                "model": cfg["model"],
                "messages": messages,
                "stream": False,
                "format": schema or "json",
                "options": {
                    "temperature": cfg["temperature"],
                    "num_predict": cfg["max_output_tokens"],
                },
            }
            if cfg.get("thinking") is not None:
                body["think"] = cfg["thinking"]
        elif cfg["backend"] == "openai_compatible":
            url = f"{self.base_url}/v1/chat/completions"
            body = {
                "model": cfg["model"],
                "messages": messages,
                "temperature": cfg["temperature"],
                "max_tokens": cfg["max_output_tokens"],
                "response_format": (
                    {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}
                    if schema
                    else {"type": "json_object"}
                ),
            }
            if cfg.get("thinking") is not None:
                # Qwen3 chat template switch (vLLM passes it to the template); without it the
                # model may open with a <think> block that is not part of the JSON answer.
                body["chat_template_kwargs"] = {"enable_thinking": cfg["thinking"]}
        else:
            raise ValueError(f"unknown LLM backend {cfg['backend']!r}")
        response = httpx.post(url, json=body, headers=self.headers, timeout=cfg["timeout_seconds"])
        response.raise_for_status()
        payload = response.json()
        if cfg["backend"] == "ollama":
            return payload["message"]["content"]
        return payload["choices"][0]["message"]["content"]


def load_cache(*files: Path) -> dict[str, str]:
    cache = {}
    for path in files:
        if path.exists():
            for line in path.read_text().splitlines():
                entry = json.loads(line)
                cache[entry["key"]] = entry["response"]
    return cache


def context_json_schema(schema: dict) -> dict:
    low, high = schema["subjective_fatigue"]
    return {
        "type": "object",
        "properties": {
            "stress": {"type": "string", "enum": schema["stress"]},
            "workout": {"type": "string", "enum": schema["workout"]},
            "travel": {"type": "boolean"},
            "illness": {"type": "boolean"},
            "subjective_fatigue": {"type": "integer", "minimum": low, "maximum": high},
        },
        "required": list(FIELDS),
        "additionalProperties": False,
    }


def schedule_json_schema(cfg: dict) -> dict:
    """One schema for every user, so the server compiles its output grammar once and reuses
    it (a schema per user made every request compile a new grammar: 36 s per schedule on an
    L4, observed 2026-11-28). The per-user bounds (start_day < n_days, at most max_events)
    are enforced by per_user_schedule instead."""
    low, high = cfg["schema"]["duration_days"]
    properties = {
        "start_day": {"type": "integer", "minimum": 0, "maximum": MAX_START_DAY},
        "name": {"type": "string"},
        "duration_days": {"type": "integer", "minimum": low, "maximum": high},
        "context": context_json_schema(cfg["schema"]),
    }
    item = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "events": {"type": "array", "items": item, "maxItems": cfg["per_user"]["max_events"]}
        },
        "required": ["events"],
    }


def validate_context(context: dict, schema: dict) -> dict:
    if not isinstance(context, dict) or set(context) != set(FIELDS):
        raise ContextError(f"context must have exactly {FIELDS}")
    low, high = schema["subjective_fatigue"]
    fatigue = context["subjective_fatigue"]
    if (
        context["stress"] not in schema["stress"]
        or context["workout"] not in schema["workout"]
        or not isinstance(context["travel"], bool)
        or not isinstance(context["illness"], bool)
        or not isinstance(fatigue, int)
        or not low <= fatigue <= high
    ):
        raise ContextError(f"context values out of schema: {context}")
    return dict(context)


def _duration(value, schema: dict) -> int:
    low, high = schema["duration_days"]
    if not isinstance(value, int) or not low <= value <= high:
        raise ContextError(f"duration_days must be an integer in [{low}, {high}]")
    return value


def validate_template(item: dict, schema: dict) -> dict:
    """One few-shot example from `seed_library`, checked like an LLM event."""
    if not isinstance(item, dict) or not isinstance(item.get("name"), str):
        raise ContextError("template needs a name")
    return {
        "name": item["name"].strip().lower().replace(" ", "_"),
        "description": str(item.get("description", ""))[:200],
        "duration_days": _duration(item.get("duration_days"), schema),
        "context": validate_context(item.get("context"), schema),
    }


def per_user_schedule(
    client: LLMClient, cfg: dict, prompt_fields: dict, n_days: int, example_names: list[str]
) -> list[dict]:
    """Events for one user from the LLM; raises ContextError when no valid answer arrives
    within llm.max_attempts (every attempt is a distinct, cached request)."""
    prompts, schema = cfg["prompts"], cfg["schema"]
    expected = cfg["sampling"]["events_per_week"] * n_days / 7
    max_events = min(cfg["per_user"]["max_events"], max(2, int(np.ceil(expected * 1.5))))
    user = prompts["per_user_user"].format(
        **prompt_fields,
        n_days=n_days,
        min_events=max(1, min(max_events - 1, int(expected * 0.5))),
        max_events=max_events,
        example_names=", ".join(example_names),
    )
    # llm.structured_output false sends no schema (plain JSON mode); answers are validated
    # the same way and invalid ones retried.
    schema_body = schedule_json_schema(cfg) if cfg["llm"].get("structured_output", True) else None
    error: Exception | None = None
    for attempt in range(cfg["llm"]["max_attempts"]):
        system = prompts["per_user_system"] + (
            "" if attempt == 0 else f"\n(Attempt {attempt + 1}.)"
        )
        try:
            answer = client.complete_json(system, user, schema_body)
            if not isinstance(answer.get("events"), list):
                raise ContextError("answer has no events list")
            events = []
            for item in answer["events"]:
                start = item["start_day"]
                if not isinstance(start, int) or not 0 <= start < n_days:
                    raise ContextError("start_day outside the schedule")
                events.append(
                    {
                        "start_day": start,
                        "name": str(item["name"]).strip().lower().replace(" ", "_"),
                        "duration_days": _duration(item["duration_days"], schema),
                        "context": validate_context(item["context"], schema),
                        "source": "llm_per_user",
                    }
                )
            # The prompt asks for at most max_events; a longer answer keeps its earliest ones.
            return sorted(events, key=lambda e: e["start_day"])[:max_events]
        except (ContextError, KeyError, TypeError, httpx.HTTPError) as exc:
            error = exc
    raise ContextError(f"no valid schedule after {cfg['llm']['max_attempts']} attempts: {error}")


def schedule_users(
    client: LLMClient,
    cfg: dict,
    jobs: list[tuple[str, dict, int]],
    example_names: list[str],
    workers: int,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[dict[str, list[dict]], dict[str, str]]:
    """Schedules for (user_id, prompt_fields, n_days) jobs from `workers` threads.

    Returns (schedules, failures): a user is in exactly one of them. Failures carry the last
    error; the caller excludes those users. Progress is reported about every 2 %."""
    schedules: dict[str, list[dict]] = {}
    failures: dict[str, str] = {}
    lock = threading.Lock()
    done = 0
    step = max(1, len(jobs) // 50)

    def run(job: tuple[str, dict, int]) -> None:
        nonlocal done
        user_id, fields, n_days = job
        try:
            events = per_user_schedule(client, cfg, fields, n_days, example_names)
            error = None
        except ContextError as exc:
            events, error = None, str(exc)
        with lock:
            if error is None:
                schedules[user_id] = events
            else:
                failures[user_id] = error
            done += 1
            if on_progress and (done % step == 0 or done == len(jobs)):
                on_progress(done, len(jobs))

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(run, jobs))
    return schedules, failures


def daily_context(n_days: int, events: list[dict], default: dict) -> list[dict]:
    """One context per day; later events never overwrite days an earlier event covers."""
    days = [{**default, "event": None} for _ in range(n_days)]
    taken = [False] * n_days
    for event in events:
        for day in range(
            event["start_day"], min(n_days, event["start_day"] + event["duration_days"])
        ):
            if not taken[day]:
                days[day] = {**event["context"], "event": event["name"]}
                taken[day] = True
    return days
