"""Serve static UI and forward a fixed set of authenticated synthetic API operations."""

import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

ALLOWED = {
    ("GET", "v1/me"),
    ("GET", "v1/tools/availability"),
    ("GET", "v1/tools/daily-summary"),
    ("POST", "v1/assistant/ask"),
}
PUBLIC_CONFIG_KEYS = {"version", "timezone", "start_date", "end_date"}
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


def create_app(*, upstream=None, config_path=None, transport=None, local_session=None):
    base = upstream or os.getenv("HEALTHOPS_WEB_API_URL", "http://127.0.0.1:8000")
    url = httpx.URL(base)
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo or url.query:
        raise ValueError("Expected a fixed HTTP API origin without credentials or query.")
    if url.path not in {"", "/"} or url.fragment:
        raise ValueError("Expected an API origin without a path or fragment.")
    config = Path(config_path or os.getenv("HEALTHOPS_WEB_DEMO_CONFIG", "/demo-state/demo.json"))
    local_session = (
        os.getenv("HEALTHOPS_WEB_LOCAL_SESSION") == "true"
        if local_session is None
        else local_session
    )

    @asynccontextmanager
    async def lifespan(app):
        # Reuse connections, but never trust ambient HTTP proxy variables for local services.
        async with httpx.AsyncClient(
            base_url=base,
            timeout=httpx.Timeout(150, connect=5),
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
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.get("/health/ready")
    def ready():
        return {"status": "ready"}

    @app.get("/demo-config")
    def demo_config():
        try:
            data = json.loads(config.read_text())
            return {
                **{key: data[key] for key in PUBLIC_CONFIG_KEYS},
                "local_session": local_session,
            }
        except (OSError, ValueError, KeyError, TypeError):
            raise HTTPException(503, "Demo initialization has not completed.") from None

    @app.post("/demo-session")
    async def demo_session(request: Request):
        # This opt-in capability is only for a loopback-bound synthetic demo, not app login.
        # Check Host against DNS rebinding and Origin/custom header against cross-site requests.
        if not local_session:
            raise HTTPException(404, "Local demo connection is disabled.")
        if (
            request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or request.headers.get("origin") != str(request.url).removesuffix("/demo-session")
            or request.headers.get("x-healthops-demo") != "connect"
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
        ):
            raise HTTPException(403, "Open the demo directly on localhost to connect.")
        try:
            credential = json.loads((config.parent / "credentials.json").read_text())
            token = credential["token"]
            if not isinstance(token, str) or not 1 <= len(token) <= 512:
                raise ValueError("Invalid credential")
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
                503, "Run make web-demo to initialize or renew the demo account."
            ) from None
        return {"token": token}

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy(path: str, request: Request):
        if (request.method, path) not in ALLOWED:
            raise HTTPException(404, "Operation not available in this demo.")
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer ") or len(auth) > 520:
            raise HTTPException(401, "Connect with a valid demo token.")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 16_384:
                raise HTTPException(413, "Request is too large.")
        client = request.app.state.upstream
        forwarded = {"Authorization": auth, "Content-Type": "application/json"}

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

    app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
    return app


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
