"""OpenTelemetry spans mirror the timing report and never carry request content."""

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from healthops import tracing
from healthops.config import Settings
from healthops.main import create_app
from healthops.timing import span


@pytest.fixture
def spans():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracing.configure(Settings(), provider=provider)
    yield exporter
    tracing.reset()


def test_tracing_is_off_by_default():
    assert Settings().trace_exporter == "none"
    assert tracing.configure(Settings()) is None


def test_stage_span_copies_outcome_model_and_tokens(spans):
    with span("router") as item:
        item.model = "google/gemini-3.5-flash-lite"
        item.prompt_tokens, item.completion_tokens = 900, 40
    with pytest.raises(RuntimeError), span("tool_execution"):
        raise RuntimeError("synthetic failure")
    router, tool = spans.get_finished_spans()
    assert router.name == "router"
    assert dict(router.attributes) == {
        "healthops.stage": "router",
        "healthops.outcome": "ok",
        "healthops.model": "google/gemini-3.5-flash-lite",
        "healthops.prompt_tokens": 900,
        "healthops.completion_tokens": 40,
    }
    assert tool.attributes["healthops.outcome"] == "error"
    assert tool.status.status_code.name == "ERROR"
    assert not tool.events  # the exception message is not recorded


def test_assistant_request_is_one_trace_without_content(spans, migrated_database, credentials):
    from test_assistant import call

    from healthops.assistant.model import ModelTurn, ScriptedChatModel

    question = "Show my steps yesterday, synthetic-marker-7f3a"
    turns = [
        call("classify_journal_turn", intent="other", language="en", events=[]),
        call(
            "route_request",
            decision="ready",
            task="summary",
            metrics=["steps"],
            time_phrase="yesterday",
            baseline_phrase="",
            language="en",
            reason="none",
        ),
    ]
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        assistant_model_backend="vertex",
        vertex_project="local",
        assistant_allow_today_override=True,
    )
    model = ScriptedChatModel([ModelTurn(tool_calls=[c]) for c in turns])
    with TestClient(create_app(settings, chat_model=model)) as client:
        response = client.post(
            "/v1/assistant/ask",
            headers=credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"},
            json={"question": question, "timezone": "UTC", "today": "2026-12-02"},
        )
    assert response.status_code == 200
    finished = spans.get_finished_spans()
    (root,) = [s for s in finished if s.parent is None and s.name.startswith("POST")]
    assert root.name == "POST /v1/assistant/ask"
    assert root.attributes["http.route"] == "/v1/assistant/ask"
    assert root.attributes["http.response.status_code"] == 200
    stages = [s for s in finished if s.context.trace_id == root.context.trace_id and s is not root]
    assert {"journal_intake", "router", "tool_execution"} <= {s.name for s in stages}
    timing_stages = {s["stage"] for s in response.json()["timing"]["spans"]}
    assert {s.name for s in stages} <= timing_stages
    for item in finished:
        assert set(item.attributes) <= tracing.ALLOWED_ATTRIBUTES
        assert "synthetic-marker" not in item.name
        assert all("synthetic-marker" not in str(v) for v in item.attributes.values())


def test_health_probes_are_not_traced(spans, client):
    assert client.get("/health/live").status_code == 200
    assert spans.get_finished_spans() == ()


def test_missing_google_credentials_disable_export_instead_of_startup(monkeypatch, caplog):
    """The GKE settings in a container without credentials must still start the API."""
    import google.auth.exceptions
    from opentelemetry.exporter import cloud_trace

    def no_credentials(**kwargs):
        raise google.auth.exceptions.DefaultCredentialsError("synthetic: no ADC")

    monkeypatch.setattr(cloud_trace, "CloudTraceSpanExporter", no_credentials)
    settings = Settings(trace_exporter="gcp", trace_project="example-project")
    assert tracing.configure(settings) is None
    assert "Trace export disabled: DefaultCredentialsError" in caplog.text
    with span("router"):  # stages still work with the no-op tracer
        pass
