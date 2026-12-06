"""Optional OpenTelemetry export of request timings, for example to Cloud Trace.

Every HTTP request becomes a server span named after its route template, and every timing
stage recorded by ``healthops.timing.span`` (journal intake, router, tools, Deep Agents, SQL
waits) becomes a child span. Spans carry only stage names, outcomes, model names, token
counts and durations, the same fields as the response's timing report. They never carry
questions, answers, health records, user IDs or credentials.

Export is off unless ``HEALTHOPS_TRACE_EXPORTER`` is ``gcp`` (Cloud Trace through the
workload's Google credentials) or ``console`` (standard output, for local inspection).
"""

import logging
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

# The OpenTelemetry API returns a no-op tracer until a provider is installed.
_tracer = trace.get_tracer("healthops")
ALLOWED_ATTRIBUTES = frozenset(
    {
        "healthops.stage",
        "healthops.outcome",
        "healthops.model",
        "healthops.prompt_tokens",
        "healthops.completion_tokens",
        "http.request.method",
        "http.route",
        "http.response.status_code",
    }
)


def configure(settings, provider=None):
    """Install a tracer provider for this process; ``provider`` lets tests capture spans."""
    global _tracer
    if provider is None:
        if settings.trace_exporter == "none":
            return None
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
        from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

        provider = TracerProvider(
            resource=Resource.create(
                {"service.name": "healthops-api", "service.version": settings.release_revision}
            ),
            sampler=ParentBased(TraceIdRatioBased(settings.trace_sample_ratio)),
        )
        if settings.trace_exporter == "gcp":
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            try:
                exporter = CloudTraceSpanExporter(project_id=settings.trace_project)
            except Exception as exc:  # noqa: BLE001 - tracing must never block startup
                # Without Google credentials (an offline container check, a laptop without
                # ADC) the API still starts; only trace export is off.
                logging.getLogger("healthops.tracing").warning(
                    "Trace export disabled: %s", type(exc).__name__
                )
                return None
        else:
            exporter = ConsoleSpanExporter()
        provider.add_span_processor(BatchSpanProcessor(exporter))
    _tracer = provider.get_tracer("healthops")
    return provider


def reset():
    """Return to the no-op tracer (tests)."""
    global _tracer
    _tracer = trace.get_tracer("healthops")


def _set(span, name, value):
    if value is not None and name in ALLOWED_ATTRIBUTES:
        span.set_attribute(name, value)


@contextmanager
def stage_span(stage):
    with _tracer.start_as_current_span(stage, record_exception=False) as span:
        _set(span, "healthops.stage", stage)
        yield span


def finish_stage(span, item):
    """Copy the finished timing stage onto its span: outcome, model and tokens only."""
    _set(span, "healthops.outcome", item.outcome)
    _set(span, "healthops.model", item.model)
    _set(span, "healthops.prompt_tokens", item.prompt_tokens)
    _set(span, "healthops.completion_tokens", item.completion_tokens)
    if item.outcome != "ok":
        span.set_status(Status(StatusCode.ERROR, item.outcome))


@contextmanager
def request_span(method, path=""):
    """Server span for one request. Kubernetes health probes are not traced."""
    if path.startswith("/health/"):
        yield trace.INVALID_SPAN
        return
    with _tracer.start_as_current_span(
        method, kind=trace.SpanKind.SERVER, record_exception=False
    ) as span:
        _set(span, "http.request.method", method)
        yield span


def finish_request(span, method, route, status):
    if route:
        span.update_name(f"{method} {route}")
        _set(span, "http.route", route)
    _set(span, "http.response.status_code", status)
    if status >= 500:
        span.set_status(Status(StatusCode.ERROR))
