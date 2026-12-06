"""Model Context Protocol server: HealthOps tools for an agent that the user brings.

An MCP client (Claude Code, Cursor, an agent built with an Agents SDK) sends JSON-RPC to
``POST /mcp`` with a HealthOps bearer token. The token, never a tool argument, decides whose
records are read, exactly as in the REST API. Every tool is read-only.

The client's own model plans and writes the answer, so the data tools make no model calls:
they return the same bounded results that the internal assistant's model receives. Two tools
add what a generic agent lacks: ``verify_claim`` and ``verify_trend`` check a statement the
agent is about to make against the recorded values, and ``ask_healthops`` runs the whole
HealthOps assistant (Gemini, routing, verification) for agents that prefer one call; it is the
only tool that uses a model and it shares the assistant's per-user rate limit.

The transport is stateless Streamable HTTP with JSON responses: each POST is complete on its
own, so any API replica behind the load balancer can serve any request.
"""

import asyncio
import json
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

from healthops.auth import current_user
from healthops.schemas import Metric
from healthops.timing import span

PATH = "/mcp"
CURRENT_USER: ContextVar[UUID | None] = ContextVar("mcp_user", default=None)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
INSTRUCTIONS = """HealthOps holds one person's synthetic wearable records from two channels
(Apple Health as healthkit, Google Health as google_health) and their workout and meal journal.
Dates are local calendar days (YYYY-MM-DD) in the given IANA timezone; windows are at most
93 days. Values use canonical units: seconds for sleep and exercise duration, count for
steps, bpm for heart rate, ms for HRV, kcal for active energy. Channels are reported
separately and are never merged. Before stating a number or a change to the user, check it
with verify_claim or verify_trend. These tools describe records; they do not diagnose."""

TimezoneArg = Annotated[str, Field(description="IANA timezone, e.g. America/New_York")]
ProviderArg = Annotated[
    Literal["healthkit", "google_health"] | None,
    Field(description="Limit to one channel; omit for both"),
]


def _timezone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ToolError(f"Unknown timezone {name!r}; use an IANA name such as UTC") from None
    return name


def _user() -> UUID:
    user = CURRENT_USER.get()
    if user is None:  # unreachable behind BearerUser; kept as a hard stop
        raise ToolError("Not authenticated")
    return user


class BearerUser:
    """ASGI wrapper: resolve the HealthOps bearer token to a user before MCP sees the request."""

    def __init__(self, app, session_factory):
        self.app = app
        self.session_factory = session_factory

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        header = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        scheme, _, token = header.partition(" ")

        def authenticate():
            credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
            with self.session_factory() as session:
                return current_user(session, credentials).id

        user = None
        if scheme.lower() == "bearer" and token:
            try:
                user = await asyncio.to_thread(authenticate)
            except HTTPException:
                user = None
        if user is None:
            body = json.dumps({"error": "invalid_token", "detail": "HealthOps bearer token"})
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"www-authenticate", b'Bearer realm="HealthOps MCP"'),
                    ],
                }
            )
            return await send({"type": "http.response.body", "body": body.encode()})
        reset = CURRENT_USER.set(user)
        try:
            await self.app(scope, receive, send)
        finally:
            CURRENT_USER.reset(reset)


def _statistics(values: list[tuple[str, Decimal]]) -> dict[str, Decimal]:
    numbers = [v for _, v in values]
    return {
        "mean": sum(numbers) / len(numbers),
        "total": sum(numbers),
        "min": min(numbers),
        "max": max(numbers),
        "latest": values[-1][1],
        "days_with_data": Decimal(len(numbers)),
    }


def _overall(verdicts: list[str]) -> str:
    known = [v for v in verdicts if v != "insufficient_data"]
    if not known:
        return "insufficient_data"
    if all(v == "supported" for v in known):
        return "supported"
    if all(v == "contradicted" for v in known):
        return "contradicted"
    return "mixed"


def build(app):
    """Create the MCP server over the application's toolbox and assistant."""
    from healthops.assistant.cards import build_cards

    server = MCPServer(
        name="HealthOps",
        title="HealthOps wearable and journal records",
        instructions=INSTRUCTIONS,
        version="0.1.0",
    )

    async def run(tool, arguments, timezone, provider=None):
        with span(f"mcp_{tool}"):
            outcome = await app.state.toolbox.execute(
                tool, json.dumps(arguments, default=str), _user(), _timezone(timezone), provider
            )
        if outcome.record.status != "ok":
            raise ToolError(outcome.record.error or f"{tool} failed: {outcome.record.status}")
        return outcome

    def cards(tool, outcome):
        evidence = dict(tool=tool, arguments=outcome.record.arguments, result=outcome.result)
        return build_cards([evidence])

    @server.tool(annotations=READ_ONLY)
    async def availability(
        start_date: date,
        end_date: date,
        timezone: TimezoneArg = "UTC",
        metrics: list[Metric] | None = None,
    ) -> dict[str, Any]:
        """Which metrics have records in a window, per channel, with days covered.

        Use first when unsure which data exists."""
        arguments = dict(start_date=start_date, end_date=end_date, metrics=metrics or [])
        return (await run("availability", arguments, timezone)).for_model

    @server.tool(annotations=READ_ONLY)
    async def daily_summary(
        metric: Metric,
        start_date: date,
        end_date: date,
        timezone: TimezoneArg = "UTC",
        provider: ProviderArg = None,
    ) -> dict[str, Any]:
        """One value per local day for one metric, per channel, with data-quality warnings."""
        arguments = dict(metric=metric, start_date=start_date, end_date=end_date)
        return (await run("daily_summary", arguments, timezone, provider)).for_model

    @server.tool(annotations=READ_ONLY)
    async def period_comparison(
        metric: Metric,
        baseline_start: date,
        baseline_end: date,
        current_start: date,
        current_end: date,
        timezone: TimezoneArg = "UTC",
        provider: ProviderArg = None,
    ) -> dict[str, Any]:
        """Compare one metric between an earlier baseline window and a later current window."""
        arguments = dict(
            metric=metric,
            baseline_start=baseline_start,
            baseline_end=baseline_end,
            current_start=current_start,
            current_end=current_end,
        )
        return (await run("period_comparison", arguments, timezone, provider)).for_model

    @server.tool(annotations=READ_ONLY)
    async def reconcile_devices(
        metric: Literal["sleep_duration", "steps", "resting_heart_rate"],
        day: date,
        timezone: TimezoneArg = "UTC",
    ) -> dict[str, Any]:
        """Model-based estimate of one day's value from both channels, with an interval.

        An estimate of agreement between devices, not proof that either device is accurate."""
        return (await run("reconcile_devices", dict(metric=metric, date=day), timezone)).for_model

    @server.tool(annotations=READ_ONLY)
    async def lookup_reference(query: str) -> dict[str, Any]:
        """Search HealthOps project documentation (definitions, warnings, methods).

        English search terms; returns quoted excerpts with sources."""
        return (await run("lookup_reference", dict(query=query), "UTC")).for_model

    @server.tool(annotations=READ_ONLY)
    async def read_journal_day(
        day: date, kind: Literal["workout", "meal", "all"] = "all"
    ) -> dict[str, Any]:
        """Workouts and meals the person logged on one day, with mapped body regions."""
        from healthops.journal import query_journal

        user = _user()

        def read():
            with app.state.session_factory() as session:
                return query_journal(day, user, session)

        with span("mcp_read_journal_day"):
            rows = await asyncio.to_thread(read)
        entries = [
            dict(kind=r["kind"], note=r["note"], activity=r["activity"], regions=r["regions"])
            | ({"duration": r["duration_text"]} if r.get("duration_text") else {})
            for r in rows
            if kind == "all" or r["kind"] == kind
        ]
        return {"day": str(day), "entries": entries}

    @server.tool(annotations=READ_ONLY)
    async def verify_claim(
        metric: Metric,
        start_date: date,
        end_date: date,
        statistic: Literal["mean", "total", "min", "max", "latest", "days_with_data"],
        value: float,
        timezone: TimezoneArg = "UTC",
        provider: ProviderArg = None,
        tolerance_percent: Annotated[float, Field(ge=0, le=20)] = 1.0,
    ) -> dict[str, Any]:
        """Check a number before stating it, e.g. "mean steps 7,800 last week".

        Computes the statistic over the days with a usable value, per channel, and returns
        supported, contradicted, mixed (channels disagree) or insufficient_data, with the
        observed values. value is in the metric's canonical unit."""
        arguments = dict(metric=metric, start_date=start_date, end_date=end_date)
        outcome = await run("daily_summary", arguments, timezone, provider)
        claimed = Decimal(str(value))
        channels = []
        for card in cards("daily_summary", outcome):
            if card.kind != "daily_table":
                continue
            values = [
                (row.date, Decimal(row.value))
                for row in card.rows
                if row.quality == "value" and row.value is not None
            ]
            if not values:
                channels.append(dict(provider=card.provider, verdict="insufficient_data"))
                continue
            observed = _statistics(values)[statistic]
            allowed = (
                Decimal(0)
                if statistic == "days_with_data"
                else abs(observed) * Decimal(str(tolerance_percent)) / 100
            )
            channels.append(
                dict(
                    provider=card.provider,
                    verdict="supported" if abs(claimed - observed) <= allowed else "contradicted",
                    observed=float(round(observed, 3)),
                    unit=card.unit,
                    days_with_data=len(values),
                    evidence_id=card.evidence_id,
                )
            )
        return {
            "verdict": _overall([c["verdict"] for c in channels]),
            "claim": dict(metric=metric, statistic=statistic, value=value),
            "window": dict(start_date=str(start_date), end_date=str(end_date)),
            "channels": channels,
        }

    @server.tool(annotations=READ_ONLY)
    async def verify_trend(
        metric: Metric,
        baseline_start: date,
        baseline_end: date,
        current_start: date,
        current_end: date,
        direction: Literal["higher", "lower", "unchanged"],
        timezone: TimezoneArg = "UTC",
        provider: ProviderArg = None,
    ) -> dict[str, Any]:
        """Check a claimed change, e.g. "resting heart rate was higher this week than last"."""
        arguments = dict(
            metric=metric,
            baseline_start=baseline_start,
            baseline_end=baseline_end,
            current_start=current_start,
            current_end=current_end,
        )
        outcome = await run("period_comparison", arguments, timezone, provider)
        channels = [
            dict(
                provider=card.provider,
                verdict=(
                    "insufficient_data"
                    if card.direction in (None, "unavailable")
                    else "supported"
                    if card.direction == direction
                    else "contradicted"
                ),
                observed_direction=card.direction,
                difference=card.difference,
                evidence_id=card.evidence_id,
            )
            for card in cards("period_comparison", outcome)
            if card.kind == "comparison"
        ]
        return {
            "verdict": _overall([c["verdict"] for c in channels]),
            "claim": dict(metric=metric, direction=direction),
            "channels": channels,
        }

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
    async def ask_healthops(question: str, timezone: TimezoneArg = "UTC") -> dict[str, Any]:
        """Ask the HealthOps assistant a question about the records in plain language.

        It routes, queries and verifies with its own model (Gemini) and returns the answer
        with evidence cards. Slower and rate limited; prefer the data tools when you can.
        Journal entries are read with read_journal_day; this tool never writes."""
        from healthops.assistant.contracts import AskRequest
        from healthops.assistant.conversations import ConversationStore
        from healthops.assistant.routed import RoutedAssistant

        assistant = app.state.assistant
        if assistant is None:
            raise ToolError("The HealthOps assistant has no model configured on this server")
        user = _user()
        limiter = app.state.assistant_limiter
        if not await asyncio.to_thread(limiter.allow, user):
            wait = await asyncio.to_thread(limiter.retry_after_seconds, user)
            raise ToolError(f"Rate limit reached; retry in {wait} s")
        request = AskRequest(question=question[:2000], timezone=_timezone(timezone))
        store = ConversationStore(app.state.session_factory)
        response = await RoutedAssistant(assistant, store).ask(request, user)
        return {
            "status": response.status,
            "completion_status": response.completion_status,
            "answer": response.answer,
            "cards": [
                dict(kind=c.kind, metric=c.metric, provider=c.provider, evidence_id=c.evidence_id)
                | ({"direction": c.direction} if c.direction else {})
                for c in response.cards
            ],
        }

    return server


def mount(app):
    """Serve the MCP server at ``/mcp`` and return it; the caller runs its session manager."""
    from starlette.routing import Route

    server = build(app)
    # Every request carries a bearer token, so a page rebinding DNS to this host still cannot
    # authenticate. The SDK's localhost-only Host check would reject the cluster's host names.
    http_app = server.streamable_http_app(
        streamable_http_path=PATH,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    endpoint = next(route.endpoint for route in http_app.routes if route.path == PATH)
    app.router.routes.append(Route(PATH, BearerUser(endpoint, app.state.session_factory)))
    return server
