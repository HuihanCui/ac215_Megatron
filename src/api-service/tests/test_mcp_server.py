"""The MCP server end to end: the official MCP client over HTTP against the running API."""

import asyncio
import json
import threading
import time
from contextlib import contextmanager
from datetime import date, timedelta

import httpx2
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from healthops.config import Settings
from healthops.main import create_app
from healthops.schemas import Metric

TOOLS = {
    "availability",
    "daily_summary",
    "period_comparison",
    "reconcile_devices",
    "lookup_reference",
    "read_journal_day",
    "verify_claim",
    "verify_trend",
    "ask_healthops",
    "log_journal_entries",
    "delete_journal_entry",
}
WRITES = {"log_journal_entries", "delete_journal_entry"}
BASELINE = date(2026, 11, 17)  # Monday; the current week starts 2026-11-24
APPLE = [6000, 6200, 6400, 6600, 6800, 7000, 7200]  # current-week mean 6600
GOOGLE = [5000, 5100, 5200, 5300, 5400, 5500, 5600]  # current-week mean 5300


@contextmanager
def serve(app, port=0):
    """Run the real ASGI app, lifespan included, on a loopback port (free one by default)."""
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(10)


def session_calls(url, headers, calls):
    """Open one MCP session, initialize, then run ``calls(session)``."""

    async def main():
        async with httpx2.AsyncClient(headers=headers, timeout=30) as http:
            async with streamable_http_client(url + "/mcp", http_client=http) as (read, write):
                async with ClientSession(read, write) as session:
                    info = await session.initialize()
                    return info, await calls(session)

    return asyncio.run(main())


async def call(session, name, **arguments):
    result = await session.call_tool(name, arguments)
    if result.is_error:
        return {"error": " ".join(getattr(c, "text", "") for c in result.content)}
    return result.structured_content or json.loads(result.content[0].text)


def settings(database_url, **overrides):
    return Settings(
        database_url=database_url, environment="local", data_mode="synthetic", **overrides
    )


def seed(engine, url, headers):
    from test_journal_banks_live import reading, seed

    rows = []
    for offset in range(14):
        day = BASELINE + timedelta(days=offset)
        current = offset >= 7
        for provider, values in (("healthkit", APPLE), ("google_health", GOOGLE)):
            value = values[offset - 7] if current else values[offset] - 1000
            rows.append(reading(provider, Metric.STEPS, day, value))
    journal = [dict(day="2026-11-30", kind="workout", activity="squat", note="Squats 3x8")]
    with httpx2.Client(base_url=url, headers=headers) as client:
        seed(client, engine, headers, rows, journal)


def test_tools_are_discoverable_and_read_only(migrated_database, credentials):
    with serve(create_app(settings(migrated_database))) as url:
        info, tools = session_calls(url, credentials[0], lambda s: s.list_tools())
    assert info.server_info.name == "HealthOps"
    assert "verify_claim" in info.instructions
    assert {t.name for t in tools.tools} == TOOLS
    assert {t.name for t in tools.tools if not t.annotations.read_only_hint} == WRITES
    delete = next(t for t in tools.tools if t.name == "delete_journal_entry")
    assert delete.annotations.destructive_hint
    schema = next(t for t in tools.tools if t.name == "verify_claim").input_schema
    assert "user" not in json.dumps(schema).lower()  # identity is never a tool argument


def test_both_protocol_eras_reach_the_tools_and_no_stream_is_offered(
    migrated_database, credentials
):
    """Hosted agents such as ChatGPT speak MCP 2026-07-28: no initialize handshake, a protocol
    envelope in every request and an Mcp-Method header. Older clients use the handshake. Both
    must reach the same tools, and neither may be told to wait on a stream that never comes."""
    from mcp.client.client import Client

    async def modern(url):
        async with httpx2.AsyncClient(headers=credentials[0], timeout=30) as http:
            transport = streamable_http_client(url + "/mcp", http_client=http)
            # "auto" probes server/discover at 2026-07-28 and falls back to the handshake on
            # any error, so a 2026-07-28 protocol version proves the modern path worked.
            async with Client(transport, mode="auto") as client:
                tools = await client.list_tools()
                return client.protocol_version, client.server_capabilities, tools

    with serve(create_app(settings(migrated_database))) as url:
        version, capabilities, tools = asyncio.run(modern(url))
        legacy, _ = session_calls(url, credentials[0], lambda s: s.list_tools())
        started = time.monotonic()
        stream = httpx2.get(
            url + "/mcp", headers=credentials[0] | {"Accept": "text/event-stream"}, timeout=10
        )
        waited = time.monotonic() - started
    assert version == "2026-07-28"
    assert {t.name for t in tools.tools} == TOOLS
    assert not capabilities.tools.list_changed  # no subscriptions/listen stream to open
    assert not legacy.capabilities.tools.list_changed
    assert stream.status_code == 405 and stream.headers["allow"] == "POST"
    assert waited < 5  # answered at once instead of holding an empty stream open


@pytest.mark.parametrize("header", [None, "Bearer not-a-real-token", "Basic abc"])
def test_requests_without_a_valid_token_are_refused(migrated_database, header):
    with serve(create_app(settings(migrated_database))) as url:
        headers = {"Authorization": header} if header else {}
        response = httpx2.post(
            url + "/mcp",
            headers=headers | {"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer")


def test_data_tools_and_claim_verification(migrated_database, credentials, engine):
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    window = dict(start_date="2026-11-24", end_date="2026-11-30")
    weeks = dict(
        baseline_start="2026-11-17",
        baseline_end="2026-11-23",
        current_start="2026-11-24",
        current_end="2026-11-30",
    )

    async def calls(session):
        return dict(
            daily=await call(session, "daily_summary", metric="steps", **window),
            apple=await call(
                session,
                "verify_claim",
                metric="steps",
                statistic="mean",
                value=6600,
                provider="healthkit",
                **window,
            ),
            wrong=await call(
                session, "verify_claim", metric="steps", statistic="mean", value=8000, **window
            ),
            both=await call(
                session, "verify_claim", metric="steps", statistic="mean", value=6600, **window
            ),
            days=await call(
                session,
                "verify_claim",
                metric="steps",
                statistic="days_with_data",
                value=7,
                **window,
            ),
            higher=await call(session, "verify_trend", metric="steps", direction="higher", **weeks),
            lower=await call(session, "verify_trend", metric="steps", direction="lower", **weeks),
            journal=await call(session, "read_journal_day", day="2026-11-30"),
            bad_zone=await call(
                session, "daily_summary", metric="steps", timezone="Mars/Olympus", **window
            ),
        )

    with serve(create_app(settings(migrated_database))) as url:
        seed(engine, url, headers)
        _, out = session_calls(url, credentials[0], calls)
    assert {p["provider"] for p in out["daily"]["providers"]} == {"healthkit", "google_health"}
    # Apple Health's current-week mean is 6600; Google Health's is 5300.
    assert out["apple"]["verdict"] == "supported"
    assert out["apple"]["channels"][0]["observed"] == 6600
    assert out["wrong"]["verdict"] == "contradicted"
    assert out["both"]["verdict"] == "mixed"  # true for one channel only
    assert out["days"]["verdict"] == "supported"
    assert out["higher"]["verdict"] == "supported"  # each day is 1000 above the week before
    assert out["lower"]["verdict"] == "contradicted"
    (entry,) = out["journal"]["entries"]
    assert (entry["note"], entry["activity"]) == ("Squats 3x8", "squat")
    assert "Unknown timezone" in out["bad_zone"]["error"]


def test_records_belong_to_the_token_holder(migrated_database, credentials, engine):
    async def calls(session):
        return await call(
            session,
            "verify_claim",
            metric="steps",
            statistic="mean",
            value=6600,
            start_date="2026-11-24",
            end_date="2026-11-30",
        )

    with serve(create_app(settings(migrated_database))) as url:
        seed(engine, url, credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"})
        _, other = session_calls(url, credentials[1], calls)
    assert other["verdict"] == "insufficient_data"


def test_ask_healthops_runs_the_assistant_and_shares_its_rate_limit(
    migrated_database, credentials, engine
):
    from test_assistant import call as scripted_call

    from healthops.assistant.model import ModelTurn, ScriptedChatModel

    route = scripted_call(
        "route_request",
        decision="ready",
        task="summary",
        metrics=["steps"],
        time_phrase="2026-11-24 to 2026-11-30",
        baseline_phrase="",
        language="en",
        reason="none",
    )
    model = ScriptedChatModel([ModelTurn(tool_calls=[route])], name="google/gemini-3.5-flash-lite")
    config = settings(
        migrated_database,
        assistant_model_backend="vertex",
        vertex_project="local",
        assistant_rate_limit_per_minute=1,
    )
    question = "Show my steps from 2026-11-24 to 2026-11-30"

    async def calls(session):
        first = await call(session, "ask_healthops", question=question)
        second = await call(session, "ask_healthops", question=question)
        return first, second

    with serve(create_app(config, chat_model=model)) as url:
        seed(engine, url, credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"})
        _, (first, second) = session_calls(url, credentials[0], calls)
    assert first["status"] == "answered"
    assert {c["provider"] for c in first["cards"]} == {"healthkit", "google_health"}
    assert "Rate limit reached" in second["error"]


def test_personal_data_mode_needs_an_explicit_opt_in(migrated_database):
    personal = Settings(database_url=migrated_database, data_mode="personal")
    assert create_app(personal).state.mcp is None
    allowed = Settings(
        database_url=migrated_database, data_mode="personal", mcp_allow_personal_data=True
    )
    assert create_app(allowed).state.mcp is not None


def test_agent_can_answer_a_clarifying_question(migrated_database, credentials, engine):
    from test_assistant import call as scripted_call

    from healthops.assistant.model import ModelTurn, ScriptedChatModel

    def route(decision, phrase):
        return ModelTurn(
            tool_calls=[
                scripted_call(
                    "route_request",
                    decision=decision,
                    task="summary",
                    metrics=["steps"],
                    time_phrase=phrase,
                    baseline_phrase="",
                    language="en",
                    reason="none",
                )
            ]
        )

    window = "2026-11-24 to 2026-11-30"
    model = ScriptedChatModel(
        [route("needs_clarification", ""), route("ready", window)],
        name="google/gemini-3.5-flash-lite",
    )
    config = settings(migrated_database, assistant_model_backend="vertex", vertex_project="local")

    async def calls(session):
        first = await call(session, "ask_healthops", question="How were my steps?")
        second = await call(
            session,
            "ask_healthops",
            question=window,
            conversation_id=first["conversation_id"],
            conversation_version=first["conversation_version"],
        )
        return first, second

    with serve(create_app(config, chat_model=model)) as url:
        seed(engine, url, credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"})
        _, (first, second) = session_calls(url, credentials[0], calls)
    assert first["status"] == "needs_clarification" and "time range" in first["answer"]
    assert second["status"] == "answered"
    assert {c["provider"] for c in second["cards"]} == {"healthkit", "google_health"}


def test_header_token_writes_go_to_the_token_holders_journal(migrated_database, credentials):
    day = str(date.today() - timedelta(days=1))

    async def calls(session):
        saved = await call(
            session,
            "log_journal_entries",
            entries=[dict(kind="workout", day=day, note="Squats 3x8", activity="squat")],
        )
        future = await call(
            session,
            "log_journal_entries",
            entries=[dict(kind="meal", day=str(date.today() + timedelta(days=2)), note="soup")],
        )
        unknown = await call(
            session,
            "log_journal_entries",
            entries=[dict(kind="workout", day=day, note="x", activity="teleportation")],
        )
        return saved, future, unknown, await call(session, "read_journal_day", day=day)

    with serve(create_app(settings(migrated_database))) as url:
        _, (saved, future, unknown, journal) = session_calls(url, credentials[0], calls)
        _, other = session_calls(
            url, credentials[1], lambda s: call(s, "read_journal_day", day=day)
        )
    assert saved["saved"][0]["regions"] == ["quads", "glutes"]
    assert "outside the last 93 days" in future["error"]
    assert "Unknown activity" in unknown["error"]
    assert [e["note"] for e in journal["entries"]] == ["Squats 3x8"]
    assert other["entries"] == []


def test_the_app_can_start_more_than_once(migrated_database, credentials):
    """The browser-test fixture loads data under one lifespan, then serves under another."""
    from fastapi.testclient import TestClient

    app = create_app(settings(migrated_database))
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "lifespan-test", "version": "0"},
        },
    }
    headers = credentials[0] | {"Accept": "application/json, text/event-stream"}
    for _ in range(2):
        with TestClient(app) as client:
            response = client.post("/mcp", headers=headers, json=initialize)
            assert response.status_code == 200, response.text
            assert response.json()["result"]["serverInfo"]["name"] == "HealthOps"
