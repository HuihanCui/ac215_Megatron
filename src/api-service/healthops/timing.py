"""Request-local monotonic timings. Never collect prompts, records or credentials."""

import asyncio
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field

from healthops import tracing


class TimingSpan(BaseModel):
    stage: str
    duration_ms: float
    outcome: str = "ok"
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    model_total_ms: float | None = None
    load_ms: float | None = None
    prompt_eval_ms: float | None = None
    generation_ms: float | None = None
    time_to_first_token_ms: float | None = None
    queue_ms: float | None = None
    mean_itl_ms: float | None = None


class TimingReport(BaseModel):
    request_id: str
    total_ms: float
    spans: list[TimingSpan] = Field(default_factory=list)


class Recorder:
    def __init__(self):
        self.request_id = uuid4().hex
        self.started = time.perf_counter()
        self.spans: list[TimingSpan] = []

    def report(self):
        return TimingReport(
            request_id=self.request_id,
            total_ms=round((time.perf_counter() - self.started) * 1000, 3),
            spans=list(self.spans),
        )


current: ContextVar[Recorder | None] = ContextVar("request_timing", default=None)


@contextmanager
def span(stage):
    """Sibling spans are additive; model-server subdurations are nested diagnostics.

    Each stage is also an OpenTelemetry span when tracing is configured (healthops.tracing).
    """
    started = time.perf_counter()
    item = TimingSpan(stage=stage, duration_ms=0)
    with tracing.stage_span(stage) as otel:
        try:
            yield item
        except BaseException as exc:
            # A deadline inside the span raises TimeoutError. An outer deadline only
            # cancels this stage. Model adapters wrap HTTPX failures with an explicit cause.
            if isinstance(exc, asyncio.CancelledError):
                item.outcome = "cancelled"
            elif isinstance(exc, (TimeoutError, httpx.TimeoutException)) or isinstance(
                exc.__cause__, httpx.TimeoutException
            ):
                item.outcome = "timeout"
            else:
                item.outcome = "error"
            raise
        finally:
            item.duration_ms = round((time.perf_counter() - started) * 1000, 3)
            tracing.finish_stage(otel, item)
            if recorder := current.get():
                recorder.spans.append(item)


def measured(stage):
    def decorate(function):
        @wraps(function)
        async def wrapped(*args, **kwargs):
            with span(stage):
                return await function(*args, **kwargs)

        return wrapped

    return decorate


@contextmanager
def request_timing():
    recorder = Recorder()
    token = current.set(recorder)
    try:
        yield recorder
    finally:
        current.reset(token)


async def model_call(model, messages, tools, stage, **options):
    with span(stage) as item:
        item.model = model.info.name
        turn = await model.complete(messages, tools, **options)
        item.prompt_tokens = turn.prompt_tokens
        item.completion_tokens = turn.completion_tokens
        for key, value in turn.server_timings.items():
            setattr(item, key, value)
        return turn


class TimingMiddleware:
    """Headers include validation/auth failures; JSON detail is added by the ask handler."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method = scope.get("method", "GET")
        with (
            request_timing() as recorder,
            tracing.request_span(method, scope.get("path", "")) as otel,
        ):

            async def timed_send(message):
                if message["type"] == "http.response.start":
                    route = getattr(scope.get("route"), "path", None)
                    tracing.finish_request(otel, method, route, message["status"])
                    report = recorder.report()
                    message = dict(message)
                    message["headers"] = [
                        *message.get("headers", []),
                        (b"x-request-id", report.request_id.encode()),
                        (b"server-timing", f"api;dur={report.total_ms:.3f}".encode()),
                    ]
                    if scope.get("path") == "/v1/assistant/ask":
                        logging.getLogger("healthops.timing").info(
                            "assistant_timing status=%s report=%s",
                            message["status"],
                            report.model_dump_json(),
                        )
                await send(message)

            await self.app(scope, receive, timed_send)
