"""Serve static UI and forward a fixed set of authenticated synthetic API operations."""

import hashlib
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

ALLOWED = {
    ("GET", "v1/me"),
    ("GET", "v1/knowledge/project-source"),
    ("GET", "v1/tools/availability"),
    ("GET", "v1/tools/daily-summary"),
    ("GET", "v1/tools/reconcile"),
    ("POST", "v1/assistant/ask"),
}
PUBLIC_SESSION = "public-synthetic-demo"  # A UI marker, never an API credential.
VISITOR_COOKIE = "__Host-healthops-visitor"
VISITOR_HEADER = "X-HealthOps-Demo-Visitor"
JOURNAL_EVENT_PATH = re.compile(
    r"v1/journal/events/[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
)
PUBLIC_CONFIG_KEYS = {"version", "timezone", "start_date", "end_date"}
# MCP and its OAuth endpoints belong to the agent that connects, not to this browser UI: the
# request keeps the agent's own Authorization header and never receives the demo credential.
AGENT_PATHS = (
    "/mcp",
    "/authorize",
    "/token",
    "/register",
    "/revoke",
    "/oauth/consent",
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/mcp",
    "/.well-known/oauth-authorization-server",
)
# Besides these, every header in MCP's own "mcp-" namespace passes in both directions. MCP
# 2026-07-28 requires Mcp-Method (and Mcp-Name for tools/call) on every request and rejects one
# without it, so a fixed list would break agents whenever the protocol adds a routing header.
AGENT_REQUEST_HEADERS = (
    "authorization",
    "content-type",
    "accept",
    "last-event-id",
)
AGENT_RESPONSE_HEADERS = (
    "content-type",
    "www-authenticate",
    "location",
    "allow",  # required on 405, which the API returns for GET /mcp
    "cache-control",
    "pragma",
    "content-security-policy",
    "x-frame-options",
    "access-control-allow-origin",
    "access-control-allow-methods",
    "access-control-allow-headers",
    "server-timing",
    "x-request-id",
)
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    ),
}


def create_app(
    *, upstream=None, config_path=None, transport=None, local_session=None, public_origin=None
):
    base = upstream or os.getenv("HEALTHOPS_WEB_API_URL", "http://127.0.0.1:8000")
    url = httpx.URL(base)
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo or url.query:
        raise ValueError("Expected a fixed HTTP API origin without credentials or query.")
    if url.path not in {"", "/"} or url.fragment:
        raise ValueError("Expected an API origin without a path or fragment.")
    upstream_timeout = float(os.getenv("HEALTHOPS_WEB_API_TIMEOUT_SECONDS", "150"))
    if not 1 <= upstream_timeout <= 1800:
        raise ValueError("API timeout must be between 1 and 1800 seconds")
    config = Path(config_path or os.getenv("HEALTHOPS_WEB_DEMO_CONFIG", "/demo-state/demo.json"))
    local_session = (
        os.getenv("HEALTHOPS_WEB_LOCAL_SESSION") == "true"
        if local_session is None
        else local_session
    )

    public_origin = (
        os.getenv("HEALTHOPS_WEB_PUBLIC_ORIGIN", "") if public_origin is None else public_origin
    )
    if public_origin:
        public_url = httpx.URL(public_origin)
        if (
            public_url.scheme != "https"
            or not public_url.host
            or public_url.userinfo
            or public_url.query
            or public_url.fragment
            or public_url.path not in {"", "/"}
            or public_url.host in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError(
                "Public demo requires one fixed HTTPS origin without credentials or path."
            )
        public_origin = str(public_url).rstrip("/")
        if local_session:
            raise ValueError("Local and public demo sessions are mutually exclusive.")

    def public_request_allowed(request):
        # TLS terminates at ingress. Trust the explicit origin and Host, not forwarded headers.
        return (
            request.headers.get("host") == public_url.netloc.decode()
            and request.headers.get("origin", "")
            in ({"", public_origin} if request.method == "GET" else {public_origin})
            and request.headers.get("sec-fetch-site", "same-origin") == "same-origin"
        )

    def read_credential():
        try:
            credential = json.loads((config.parent / "credentials.json").read_text())
            token = credential["token"]
            if (
                not isinstance(token, str)
                or not 1 <= len(token) <= 512
                or not credential["user_id"]
            ):
                raise ValueError("Invalid credential")
            return credential
        except (OSError, ValueError, KeyError, TypeError):
            raise HTTPException(503, "Demo account initialization is unavailable.") from None

    @asynccontextmanager
    async def lifespan(app):
        # Reuse connections, but never trust ambient HTTP proxy variables for local services.
        async with httpx.AsyncClient(
            base_url=base,
            timeout=httpx.Timeout(upstream_timeout, connect=5),
            transport=transport,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            app.state.upstream = client
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def headers(request, call_next):
        started = time.perf_counter()
        request.state.timings = []
        response = await call_next(request)
        timings = [
            response.headers.get("Server-Timing", ""),
            *request.state.timings,
            f"web_total;dur={(time.perf_counter() - started) * 1000:.3f}",
        ]
        response.headers["Server-Timing"] = ", ".join(item for item in timings if item)
        if request.url.path in AGENT_PATHS:
            # The consent page posts and then redirects to the agent's registered callback;
            # its own policy names that origin, which the UI's form-action 'self' would block.
            for key, value in SECURITY_HEADERS.items():
                response.headers.setdefault(key, value)
        else:
            response.headers.update(SECURITY_HEADERS)
        return response

    @app.get("/health/ready")
    def ready():
        return {"status": "ready"}

    @app.get("/demo-config")
    async def demo_config(request: Request):
        try:
            data = json.loads(config.read_text())
            rolling = data.get("rolling_dates") is True
            if rolling:
                if not (local_session or public_origin):
                    raise ValueError("Demo sessions disabled")
                credential = read_credential()
                headers = {"Authorization": f"Bearer {credential['token']}"}
                client = request.app.state.upstream
                identity = await client.get("/v1/me", headers=headers)
                identity.raise_for_status()
                account = identity.json()
                if (
                    account.get("data_mode") != "synthetic"
                    or account.get("id") != credential["user_id"]
                ):
                    raise ValueError("Unexpected demo identity")
                response = await client.post("/v1/demo/refresh", headers=headers)
                response.raise_for_status()
                data = response.json()
                if (
                    data.get("version") != "web-demo-v3"
                    or data.get("timezone") != "America/New_York"
                    or date.fromisoformat(data["start_date"])
                    != date.fromisoformat(data["end_date"]) - timedelta(days=29)
                ):
                    raise ValueError("Unexpected rolling date window")
            return {
                **{key: data[key] for key in PUBLIC_CONFIG_KEYS},
                "rolling_dates": rolling,
                "request_timeout_ms": int(upstream_timeout * 1000) + 5000,
                "local_session": local_session,
                "public_session": bool(public_origin),
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError):
            raise HTTPException(503, "Demo initialization is unavailable.") from None

    @app.post("/demo-session")
    async def demo_session(request: Request):
        if not local_session and not public_origin:
            raise HTTPException(404, "Local demo connection is disabled.")
        same_origin = (
            public_request_allowed(request)
            if public_origin
            else (
                request.url.hostname in {"localhost", "127.0.0.1", "::1"}
                and request.headers.get("origin") == str(request.url).removesuffix("/demo-session")
                and request.headers.get("sec-fetch-site", "same-origin") == "same-origin"
            )
        )
        if not same_origin or request.headers.get("x-healthops-demo") != "connect":
            raise HTTPException(403, "Open the demo directly on its configured origin to connect.")
        try:
            try:
                credential = read_credential()
            except HTTPException:
                raise ValueError("Missing demo account") from None
            token = credential["token"]
            identity = await request.app.state.upstream.get(
                "/v1/me", headers={"Authorization": f"Bearer {token}"}
            )
            identity.raise_for_status()
            account = identity.json()
            if (
                account.get("data_mode") != "synthetic"
                or account.get("id") != credential["user_id"]
            ):
                raise ValueError("Unexpected account")
        except (OSError, ValueError, KeyError, TypeError, AttributeError, httpx.HTTPError):
            raise HTTPException(
                503,
                (
                    "The demo account is temporarily unavailable."
                    if public_origin
                    else "Run make web-demo to initialize or renew the demo account."
                ),
            ) from None
        if not public_origin:
            return {"token": token}
        response = JSONResponse({"token": PUBLIC_SESSION})
        visitor = request.cookies.get(VISITOR_COOKIE, "")
        if not re.fullmatch("[0-9a-f]{64}", visitor):
            visitor = secrets.token_hex(32)
        response.set_cookie(
            VISITOR_COOKIE,
            visitor,
            httponly=True,
            secure=True,
            samesite="strict",
            path="/",
            max_age=30 * 86400,
        )
        return response

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy(path: str, request: Request):
        journal_read = request.method == "GET" and path in {"v1/journal/events", "v1/journal/days"}
        journal_edit = (
            request.method in {"PUT", "DELETE"} and JOURNAL_EVENT_PATH.fullmatch(path) is not None
        )
        journal_write = journal_edit or (
            not public_origin and request.method == "POST" and path == "v1/journal/events"
        )
        if not (journal_read or journal_write) and (request.method, path) not in ALLOWED:
            raise HTTPException(404, "Operation not available in this demo.")
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer ") or len(auth) > 520:
            raise HTTPException(401, "Connect with a valid demo token.")
        expected_identity = None
        if public_origin:
            if not public_request_allowed(request):
                raise HTTPException(403, "Use the configured demo origin.")
            if auth != f"Bearer {PUBLIC_SESSION}":
                raise HTTPException(401, "Connect to the public synthetic demo.")
            credential = read_credential()
            auth = f"Bearer {credential['token']}"
            expected_identity = credential["user_id"]
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 16_384:
                raise HTTPException(413, "Request is too large.")
        client = request.app.state.upstream
        forwarded = {"Authorization": auth, "Content-Type": "application/json"}

        visitor_request = public_origin and (
            journal_read or journal_write or path == "v1/assistant/ask"
        )
        if visitor_request:
            visitor = request.cookies.get(VISITOR_COOKIE, "")
            if not re.fullmatch("[0-9a-f]{64}", visitor):
                raise HTTPException(401, "Reconnect to establish your visitor session.")
            forwarded[VISITOR_HEADER] = hashlib.sha256(visitor.encode()).hexdigest()
        if journal_write or path == "v1/assistant/ask":
            forwarded["X-HealthOps-Data-Kind"] = "synthetic"

        async def upstream_call(stage, method, path, **kwargs):
            started = time.perf_counter()
            try:
                return await client.request(method, path, **kwargs)
            finally:
                request.state.timings.append(
                    f"{stage};dur={(time.perf_counter() - started) * 1000:.3f}"
                )

        try:
            # Reject personal/development backends before fetching charts or invoking a model.
            identity = await upstream_call("web_identity", "GET", "/v1/me", headers=forwarded)
            if identity.status_code != 200:
                return relay(identity)
            account = identity.json()
            if not isinstance(account, dict):
                raise ValueError("Invalid identity response")
            if account.get("data_mode") != "synthetic":
                raise HTTPException(403, "This web demo requires a synthetic environment.")
            if expected_identity is not None and account.get("id") != expected_identity:
                raise HTTPException(
                    403, "The synthetic demo account does not match its configuration."
                )
            if visitor_request and identity.headers.get("X-HealthOps-Visitor-Scope") != "1":
                raise HTTPException(503, "The API does not yet support private visitor journals.")
            if path == "v1/me":
                return relay(identity)
            result = await upstream_call(
                "web_upstream",
                request.method,
                "/" + path,
                params=request.query_params.multi_items(),
                content=bytes(body),
                headers=forwarded,
            )
            return relay(result)
        except httpx.TimeoutException:
            return JSONResponse({"detail": "The API timed out. Start a new question."}, 504)
        except (httpx.RequestError, ValueError):
            return JSONResponse({"detail": "The API is temporarily unavailable."}, 502)

    async def agent(request: Request):
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 1_048_576:
                raise HTTPException(413, "Request is too large.")
        headers = agent_headers(request.headers, AGENT_REQUEST_HEADERS)
        started = time.perf_counter()
        try:
            result = await request.app.state.upstream.request(
                request.method,
                request.url.path,
                params=request.query_params.multi_items(),
                content=bytes(body),
                headers=headers,  # never cookies, never the demo credential
            )
        except httpx.TimeoutException:
            return JSONResponse({"detail": "The API timed out."}, 504)
        except httpx.RequestError:
            return JSONResponse({"detail": "The API is temporarily unavailable."}, 502)
        finally:
            request.state.timings.append(
                f"web_agent;dur={(time.perf_counter() - started) * 1000:.3f}"
            )
        kept = agent_headers(result.headers, AGENT_RESPONSE_HEADERS)
        # OAuth redirects (to the consent page, then to the agent's callback) pass through.
        return Response(result.content, status_code=result.status_code, headers=kept)

    for path in AGENT_PATHS:
        app.add_api_route(path, agent, methods=["GET", "POST", "OPTIONS", "DELETE"])

    app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
    return app


def agent_headers(headers, names):
    """The listed headers plus MCP's own ("mcp-" prefixed); never cookies or other headers."""
    return {k: v for k, v in headers.items() if k in names or k.startswith("mcp-")}


def relay(response):
    headers = {}
    for key in ("retry-after", "www-authenticate", "content-type", "server-timing", "x-request-id"):
        if key in response.headers:
            headers[key] = response.headers[key]
    # Never forward redirects (or credentials) to a second origin.
    if 300 <= response.status_code < 400:
        return JSONResponse({"detail": "Unexpected API redirect."}, 502)
    return Response(response.content, status_code=response.status_code, headers=headers)


app = create_app()
