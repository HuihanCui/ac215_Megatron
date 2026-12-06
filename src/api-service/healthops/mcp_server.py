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

Two ways to authenticate. With ``HEALTHOPS_MCP_PUBLIC_URL`` set on a synthetic deployment, the
server is also an OAuth 2.1 authorization server (``healthops.mcp_oauth``): hosted agents such
as ChatGPT discover it, register, ask the person for consent and receive tokens for the demo
account plus a private journal for that connection. Without it, clients send a HealthOps API
token in the Authorization header. Both resolve to the same identity: whose records are read
and whose journal is written, never a tool argument.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from healthops.auth import current_user
from healthops.schemas import Metric
from healthops.timing import span

PATH = "/mcp"
CURRENT_USER: ContextVar[UUID | None] = ContextVar("mcp_user", default=None)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
ALL_SCOPES = frozenset({"healthops:read", "journal:write"})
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


def _identity() -> tuple[UUID, UUID, frozenset[str]]:
    """Records owner, journal owner and scopes of the current request."""
    if (user := CURRENT_USER.get()) is not None:  # API token in the header
        return user, user, ALL_SCOPES
    token = get_access_token()  # OAuth (or API token) checked by the SDK's bearer middleware
    if token is None or not token.subject:
        raise ToolError("Not authenticated")
    return UUID(token.subject), UUID((token.claims or {})["owner"]), frozenset(token.scopes)


def _user() -> UUID:
    return _identity()[0]


class NewEntry(BaseModel):
    kind: Literal["workout", "meal"]
    day: date
    note: str = Field(min_length=1, max_length=500, description="The person's own words")
    activity: str | None = Field(
        default=None,
        description="Workout catalog ID such as squat or lat_pulldown; omit to map it from note",
    )
    duration: str | None = Field(default=None, max_length=100, description="Workouts only")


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


def build(app, *, provider=None):
    """Create the MCP server over the application's toolbox and assistant.

    ``provider`` (healthops.mcp_oauth.Provider) turns on the OAuth authorization endpoints.
    """
    from healthops.assistant.cards import build_cards

    auth = {}
    if provider is not None:
        from mcp.server.auth.settings import (
            AuthSettings,
            ClientRegistrationOptions,
            RevocationOptions,
        )

        from healthops.mcp_oauth import READ, SCOPES

        auth = dict(
            auth_server_provider=provider,
            auth=AuthSettings(
                issuer_url=provider.public_url,
                resource_server_url=provider.resource,
                required_scopes=[READ],
                client_registration_options=ClientRegistrationOptions(
                    enabled=True, valid_scopes=SCOPES, default_scopes=SCOPES
                ),
                revocation_options=RevocationOptions(enabled=True),
                validate_token_resource=False,  # load_access_token checks the resource itself
            ),
        )
    server = MCPServer(
        name="HealthOps",
        title="HealthOps wearable and journal records",
        instructions=INSTRUCTIONS,
        version="0.2.0",
        # No subscriptions/listen stream: the tool list never changes, stateless replicas have
        # no shared bus to fan events out, and the web gateway relays whole responses. Both
        # protocol eras then advertise listChanged false, so clients do not open a stream.
        subscriptions=False,
        **auth,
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

        owner = _identity()[1]

        def read():
            with app.state.session_factory() as session:
                return query_journal(day, owner, session)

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

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=False
        )
    )
    async def log_journal_entries(
        entries: Annotated[list[NewEntry], Field(min_length=1, max_length=10)],
        timezone: TimezoneArg = "UTC",
    ) -> dict[str, Any]:
        """Save workouts or meals the person reported doing or eating, in their journal.

        Log only what the person said happened, after they confirm. Dates are local days
        within the last 93 days. Returns the saved entries with ids for delete_journal_entry."""
        from healthops.journal import (
            REGIONS,
            Entry,
            resolve_exercise,
            save_journal_events,
            workout_regions,
        )

        _, owner, scopes = _identity()
        if "journal:write" not in scopes:
            raise ToolError("This connection was not granted journal:write")
        today = datetime.now(ZoneInfo(_timezone(timezone))).date()
        saved = []
        for item in entries:
            if not today - timedelta(days=93) <= item.day <= today:
                raise ToolError(f"{item.day} is outside the last 93 days ending {today}")
            if item.kind == "meal":
                if item.activity not in (None, "unknown") or item.duration:
                    raise ToolError("Meals take no activity or duration")
                activity = "unknown"
            elif item.activity is None:
                activity = resolve_exercise(item.note)
            elif item.activity in REGIONS:
                activity = item.activity
            else:
                raise ToolError(f"Unknown activity {item.activity!r}; omit it to map from note")
            saved.append(
                Entry(
                    id=uuid4(),
                    day=item.day,
                    kind=item.kind,
                    note=item.note,
                    activity=activity,
                    duration_text=item.duration if item.kind == "workout" else None,
                )
            )

        def write():
            with app.state.session_factory() as session:
                save_journal_events(saved, owner, session)

        with span("mcp_log_journal_entries"):
            await asyncio.to_thread(write)
        return {
            "saved": [
                dict(id=str(e.id), day=str(e.day), kind=e.kind, note=e.note, activity=e.activity)
                | dict(
                    regions=["digestive"]
                    if e.kind == "meal"
                    else workout_regions(e.activity, e.note)
                )
                for e in saved
            ]
        }

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=True, idempotent_hint=True
        )
    )
    async def delete_journal_entry(entry_id: UUID) -> dict[str, Any]:
        """Delete one journal entry by id, for example to undo a wrong log."""
        from sqlalchemy import text

        _, owner, scopes = _identity()
        if "journal:write" not in scopes:
            raise ToolError("This connection was not granted journal:write")

        def delete():
            with app.state.session_factory() as session:
                result = session.execute(
                    text("DELETE FROM journal_events WHERE user_id=:owner AND id=:id"),
                    {"owner": owner, "id": entry_id},
                )
                session.commit()
                return result.rowcount

        with span("mcp_delete_journal_entry"):
            deleted = await asyncio.to_thread(delete)
        return {"deleted": deleted}

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
    async def ask_healthops(
        question: str,
        timezone: TimezoneArg = "UTC",
        conversation_id: UUID | None = None,
        conversation_version: int | None = None,
    ) -> dict[str, Any]:
        """Ask the HealthOps assistant a question about the records in plain language.

        It routes, queries and verifies with its own model (Gemini) and returns the answer
        with evidence cards. Slower and rate limited; prefer the data tools when you can.
        When it asks a clarifying question, answer by calling again with the returned
        conversation_id and conversation_version. Journal entries are read with
        read_journal_day; this tool never writes."""
        from healthops.assistant.contracts import AskRequest
        from healthops.assistant.conversations import ConversationConflict, ConversationStore
        from healthops.assistant.routed import RoutedAssistant

        assistant = app.state.assistant
        if assistant is None:
            raise ToolError("The HealthOps assistant has no model configured on this server")
        records, owner, _ = _identity()
        limiter = app.state.assistant_limiter
        if not await asyncio.to_thread(limiter.allow, owner):
            wait = await asyncio.to_thread(limiter.retry_after_seconds, owner)
            raise ToolError(f"Rate limit reached; retry in {wait} s")
        try:
            request = AskRequest(
                question=question[:2000],
                timezone=_timezone(timezone),
                conversation_id=conversation_id,
                conversation_version=conversation_version,
            )
        except ValueError as exc:
            raise ToolError(str(exc).splitlines()[0]) from None
        store = ConversationStore(app.state.session_factory)
        try:
            response = await RoutedAssistant(assistant, store).ask(
                request, owner, records_owner=records
            )
        except ConversationConflict:
            raise ToolError("That clarification expired or was answered; ask again") from None
        result = {
            "status": response.status,
            "completion_status": response.completion_status,
            "answer": response.answer,
            "cards": [
                dict(kind=c.kind, metric=c.metric, provider=c.provider, evidence_id=c.evidence_id)
                | ({"direction": c.direction} if c.direction else {})
                for c in response.cards
            ],
        }
        if response.conversation_id:
            result |= dict(
                conversation_id=str(response.conversation_id),
                conversation_version=response.conversation_version,
            )
        return result

    return server


# One option set, used for the routes at mount time and for every lifespan's session manager.
HTTP_OPTIONS = dict(
    streamable_http_path=PATH,
    stateless_http=True,
    json_response=True,
    # Every request carries a bearer token, so a page rebinding DNS to this host still cannot
    # authenticate. The SDK's localhost-only Host check would reject the cluster's host names.
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


class CurrentSessions:
    """ASGI endpoint for /mcp that uses the session manager of the running lifespan.

    The SDK's session manager runs once per instance, while an application may start more
    than once (tests, or a fixture that loads data before serving). ``sessions`` creates a
    fresh manager for each lifespan; requests go to whichever one is running.
    """

    def __init__(self, server):
        self.server = server

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "GET":
            # A stateless server never sends messages of its own, so it offers no GET stream.
            # The specification's answer is 405; the SDK's handshake-era path would instead
            # hold an empty stream open until a proxy times out.
            await send(
                {
                    "type": "http.response.start",
                    "status": 405,
                    "headers": [(b"allow", b"POST"), (b"content-length", b"0")],
                }
            )
            return await send({"type": "http.response.body", "body": b""})
        await self.server.session_manager.asgi_app(scope, receive, send)


@asynccontextmanager
async def sessions(server):
    """Run a new session manager for one application lifespan."""
    server.streamable_http_app(**HTTP_OPTIONS)  # replaces the server's session manager
    async with server.session_manager.run():
        yield


def mount(app):
    """Serve MCP (and OAuth, when configured) and return the server.

    Call last in create_app: in OAuth mode the SDK's application is mounted at the root and
    answers every path that no earlier route matched. The application's lifespan must enter
    ``sessions(server)``.
    """
    from starlette.routing import Route

    from healthops.mcp_oauth import READ, Provider, consent_router

    settings = app.state.settings
    provider = None
    if settings.mcp_public_url and settings.data_mode == "synthetic":
        provider = Provider(
            app.state.session_factory, settings.mcp_public_url, settings.mcp_oauth_account_name
        )
    server = build(app, provider=provider)
    endpoint = CurrentSessions(server)
    if provider is None:
        app.router.routes.append(Route(PATH, BearerUser(endpoint, app.state.session_factory)))
        return server
    from mcp.server.auth.middleware.bearer_auth import RequireAuthMiddleware
    from mcp.server.auth.routes import build_resource_metadata_url

    # Keep the SDK's discovery, OAuth endpoints and bearer middleware; point /mcp at the
    # running session manager instead of the one created here.
    http_app = server.streamable_http_app(**HTTP_OPTIONS)
    guarded = RequireAuthMiddleware(
        endpoint, [READ], build_resource_metadata_url(provider.resource)
    )
    http_app.router.routes = [
        Route(PATH, guarded) if getattr(route, "path", None) == PATH else route
        for route in http_app.router.routes
    ]
    app.include_router(consent_router(provider))
    app.mount("/", http_app)
    return server
