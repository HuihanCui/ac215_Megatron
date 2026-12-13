import hashlib
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from web.main import create_app


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "demo.json"
    path.write_text(
        json.dumps(
            {
                "version": "web-demo-v1",
                "timezone": "America/New_York",
                "start_date": "2026-10-14",
                "end_date": "2026-11-24",
                "token": "must-not-be-exposed",
            }
        )
    )
    return path


def client(config, handler):
    return TestClient(create_app(config_path=config, transport=httpx.MockTransport(handler)))


def test_static_and_public_metadata_never_expose_credentials(config):
    with client(config, lambda r: httpx.Response(500)) as web:
        assert web.get("/health/ready").json() == {"status": "ready"}
        response = web.get("/")
        assert "Your days, at a glance." in response.text
        assert 'id="token"' not in response.text
        assert 'id="account-page"' not in response.text
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["cache-control"] == "no-store"
        assert "token" not in web.get("/demo-config").json()
        assert web.get("/credentials.json").status_code == 404


def test_missing_or_invalid_metadata_is_explicit(tmp_path):
    path = tmp_path / "demo.json"
    with client(path, lambda r: httpx.Response(500)) as web:
        assert web.get("/demo-config").status_code == 503
        path.write_text('{"version": 1}')
        assert web.get("/demo-config").status_code == 503


def test_local_session_is_opt_in(config):
    with client(config, lambda r: httpx.Response(500)) as web:
        assert web.post("/demo-session").status_code == 404


@pytest.mark.parametrize("mode", ["synthetic", "personal", "development"])
def test_local_session_checks_identity_and_keeps_token_out_of_public_config(config, mode):
    (config.parent / "credentials.json").write_text(
        json.dumps({"token": "synthetic-secret", "user_id": "demo"})
    )

    def upstream(request):
        assert request.headers["authorization"] == "Bearer synthetic-secret"
        return httpx.Response(200, json={"id": "demo", "data_mode": mode})

    app = create_app(
        config_path=config, transport=httpx.MockTransport(upstream), local_session=True
    )
    with TestClient(app, base_url="http://localhost:3000") as web:
        response = web.post(
            "/demo-session",
            headers={"Origin": "http://localhost:3000", "X-HealthOps-Demo": "connect"},
        )
        assert response.status_code == (200 if mode == "synthetic" else 503)
        assert response.headers["cache-control"] == "no-store"
        if mode == "synthetic":
            assert response.json() == {"token": "synthetic-secret"}
        assert "synthetic-secret" not in web.get("/demo-config").text
        assert web.get("/credentials.json").status_code == 404


@pytest.mark.parametrize(
    "host,origin,header",
    [
        ("localhost:3000", "https://evil.invalid", "connect"),
        ("evil.invalid", "http://evil.invalid", "connect"),
        ("localhost:3000", "http://localhost:3000", ""),
    ],
)
def test_local_session_rejects_cross_site_and_rebinding_before_reading_credentials(
    config, host, origin, header
):
    app = create_app(config_path=config, local_session=True)
    with TestClient(app, base_url="http://" + host) as web:
        assert (
            web.post(
                "/demo-session", headers={"Origin": origin, "X-HealthOps-Demo": header}
            ).status_code
            == 403
        )


def test_local_session_missing_credentials_is_actionable(config):
    with TestClient(
        create_app(config_path=config, local_session=True), base_url="http://localhost:3000"
    ) as web:
        response = web.post(
            "/demo-session",
            headers={"Origin": "http://localhost:3000", "X-HealthOps-Demo": "connect"},
        )
        assert response.status_code == 503
        assert "make web-demo" in response.text


@pytest.mark.parametrize("mode", ["personal", "development", None])
def test_other_data_environments_are_rejected_before_tool_access(config, mode):
    calls = []

    def upstream(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"data_mode": mode})

    with client(config, upstream) as web:
        response = web.get("/api/v1/tools/daily-summary", headers={"Authorization": "Bearer demo"})
        assert response.status_code == 403
        assert calls == ["/v1/me"]


def test_authentication_required_and_operations_allowlisted(config):
    def no_calls(request):
        pytest.fail("Forbidden operation must never reach the upstream")

    with client(config, no_calls) as web:
        assert web.get("/api/v1/me").status_code == 401
        assert (
            web.get("/api/v1/me", headers={"Authorization": "Bearer " + "x" * 600}).status_code
            == 401
        )
        assert web.post("/api/v1/observations/batch").status_code == 404
        assert web.delete("/api/v1/me").status_code == 404
        assert web.get("/api/https://example.com").status_code == 404
        assert (
            web.post(
                "/api/v1/assistant/ask",
                content=b"x" * 17000,
                headers={"Authorization": "Bearer demo"},
            ).status_code
            == 413
        )


def test_real_request_contract_and_business_error_are_preserved(config):
    calls = []

    def upstream(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer demo"
        if request.url.path == "/v1/me":
            return httpx.Response(200, json={"id": "alice", "data_mode": "synthetic"})
        if request.method == "GET":
            assert request.url.params["metric"] == "steps"
            return httpx.Response(200, json={"providers": []})
        assert json.loads(request.content) == {"question": "steps", "timezone": "UTC"}
        return httpx.Response(200, json={"status": "model_error", "answer": "Unavailable"})

    with client(config, upstream) as web:
        auth = {"Authorization": "Bearer demo"}
        assert web.get("/api/v1/me", headers=auth).json()["id"] == "alice"
        assert web.get("/api/v1/tools/daily-summary?metric=steps", headers=auth).status_code == 200
        result = web.post(
            "/api/v1/assistant/ask", headers=auth, json={"question": "steps", "timezone": "UTC"}
        )
        assert result.status_code == 200 and result.json()["status"] == "model_error"
        assert len(calls) == 5


@pytest.mark.parametrize("status", [401, 409, 422, 429, 503])
def test_http_failures_and_retry_headers_are_preserved(config, status):
    with client(
        config,
        lambda r: httpx.Response(status, json={"detail": "failure"}, headers={"Retry-After": "42"}),
    ) as web:
        response = web.get("/api/v1/me", headers={"Authorization": "Bearer demo"})
        assert response.status_code == status
        assert response.headers["retry-after"] == "42"


@pytest.mark.parametrize(
    "kind,expected",
    [("timeout", 504), ("network", 502), ("invalid", 502), ("shape", 502), ("redirect", 502)],
)
def test_upstream_failures_do_not_leak_details(config, kind, expected):
    def upstream(request):
        if kind == "timeout":
            raise httpx.ReadTimeout("sensitive diagnostic")
        if kind == "network":
            raise httpx.ConnectError("sensitive diagnostic")
        if kind == "invalid":
            return httpx.Response(200, text="not json")
        if kind == "shape":
            return httpx.Response(200, json=[])
        return httpx.Response(302, headers={"Location": "https://elsewhere.invalid"})

    with client(config, upstream) as web:
        response = web.get("/api/v1/me", headers={"Authorization": "Bearer demo"})
        assert response.status_code == expected
        assert "sensitive" not in response.text
        assert "location" not in response.headers


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "http://u:p@api", "http://api/path", "http://api?x=1", "http://api/#x"],
)
def test_upstream_origin_is_server_configuration_only(url):
    with pytest.raises(ValueError):
        create_app(upstream=url)


def test_timing_headers_survive_gateway_without_forwarding_sensitive_headers(config):
    def upstream(request):
        if request.url.path == "/v1/me":
            return httpx.Response(200, json={"data_mode": "synthetic"})
        return httpx.Response(
            200,
            json={"status": "needs_clarification"},
            headers={
                "Server-Timing": "api;dur=12.5",
                "X-Request-ID": "synthetic-request",
                "Set-Cookie": "secret=must-not-forward",
            },
        )

    with client(config, upstream) as web:
        response = web.post(
            "/api/v1/assistant/ask", headers={"Authorization": "Bearer demo"}, json={}
        )
        assert response.headers["X-Request-ID"] == "synthetic-request"
        assert "Set-Cookie" not in response.headers
        for stage in ("api", "web_identity", "web_upstream", "web_total"):
            assert stage + ";dur=" in response.headers["Server-Timing"]


@pytest.mark.parametrize(
    "origin",
    [
        "http://demo.example",
        "https://localhost",
        "https://user:pass@demo.example",
        "https://demo.example/path",
        "https://demo.example?token=x",
    ],
)
def test_public_session_requires_explicit_https_origin(config, origin):
    with pytest.raises(ValueError, match="HTTPS origin"):
        create_app(config_path=config, public_origin=origin)


def test_public_and_local_sessions_cannot_be_combined(config):
    with pytest.raises(ValueError, match="mutually exclusive"):
        create_app(config_path=config, local_session=True, public_origin="https://demo.example")


def test_public_session_never_discloses_backend_token_and_allows_only_demo_routes(config):
    (config.parent / "credentials.json").write_text(
        json.dumps({"token": "server-only-secret", "user_id": "demo"})
    )
    calls = []

    def upstream(request):
        calls.append(request.url.path)
        assert request.headers["authorization"] == "Bearer server-only-secret"
        if request.url.path == "/v1/me":
            return httpx.Response(
                200,
                json={"id": "demo", "data_mode": "synthetic"},
                headers={"X-HealthOps-Visitor-Scope": "1"},
            )
        return httpx.Response(200, json={"status": "answered"})

    app = create_app(
        config_path=config,
        transport=httpx.MockTransport(upstream),
        public_origin="https://demo.example",
    )
    with TestClient(app, base_url="https://demo.example") as web:
        meta = web.get("/demo-config").json()
        assert meta["public_session"] and not meta["local_session"]
        session = web.post(
            "/demo-session",
            headers={"Origin": "https://demo.example", "X-HealthOps-Demo": "connect"},
        )
        assert session.status_code == 200
        assert session.json() == {"token": "public-synthetic-demo"}
        assert "server-only-secret" not in session.text
        headers = {
            "Authorization": "Bearer public-synthetic-demo",
            "Origin": "https://demo.example",
        }
        assert web.get("/api/v1/me", headers=headers).status_code == 200
        assert (
            web.post(
                "/api/v1/assistant/ask", headers=headers, json={"question": "steps?"}
            ).status_code
            == 200
        )
        calls.clear()
        assert web.post("/api/v1/observations/batch", headers=headers, json={}).status_code == 404
        assert (
            web.get(
                "/api/v1/me", headers={"Authorization": "Bearer arbitrary-user-token"}
            ).status_code
            == 401
        )
        assert calls == []
        assert web.get("/credentials.json").status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"Origin": "https://evil.example"},
        {"Host": "evil.example"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": ""},
    ],
)
def test_public_session_and_ask_reject_cross_site_before_upstream(config, change):
    calls = []
    app = create_app(
        config_path=config,
        transport=httpx.MockTransport(lambda r: calls.append(r)),
        public_origin="https://demo.example",
    )
    with TestClient(app, base_url="https://demo.example") as web:
        headers = {
            "Origin": "https://demo.example",
            "X-HealthOps-Demo": "connect",
            "Authorization": "Bearer public-synthetic-demo",
            **change,
        }
        assert web.post("/demo-session", headers=headers).status_code == 403
        assert web.post("/api/v1/assistant/ask", headers=headers, json={}).status_code == 403
        assert calls == []


@pytest.mark.parametrize(
    "identity", [{"id": "wrong", "data_mode": "synthetic"}, {"id": "demo", "data_mode": "personal"}]
)
def test_public_account_mismatch_fails_before_health_data_access(config, identity):
    (config.parent / "credentials.json").write_text(
        json.dumps({"token": "server-secret", "user_id": "demo"})
    )
    paths = []

    def upstream(request):
        paths.append(request.url.path)
        return httpx.Response(200, json=identity)

    app = create_app(
        config_path=config,
        transport=httpx.MockTransport(upstream),
        public_origin="https://demo.example",
    )
    with TestClient(app, base_url="https://demo.example") as web:
        assert (
            web.get(
                "/api/v1/tools/availability",
                headers={"Authorization": "Bearer public-synthetic-demo"},
            ).status_code
            == 403
        )
        assert paths == ["/v1/me"]


def test_public_reconciliation_check_remains_synthetic_and_server_authenticated(config):
    (config.parent / "credentials.json").write_text(
        json.dumps({"token": "server-secret", "user_id": "demo"})
    )
    paths = []

    def upstream(request):
        paths.append(request.url.path)
        assert request.headers["authorization"] == "Bearer server-secret"
        if request.url.path == "/v1/me":
            return httpx.Response(200, json={"id": "demo", "data_mode": "synthetic"})
        assert request.url.path == "/v1/tools/reconcile"
        assert request.url.params["metric"] == "resting_heart_rate"
        return httpx.Response(200, json={"artifact_sha256": "a" * 64, "q50": "65"})

    app = create_app(
        config_path=config,
        transport=httpx.MockTransport(upstream),
        public_origin="https://demo.example",
    )
    with TestClient(app, base_url="https://demo.example") as web:
        result = web.get(
            "/api/v1/tools/reconcile?metric=resting_heart_rate&date=2026-11-24&timezone=UTC",
            headers={"Authorization": "Bearer public-synthetic-demo"},
        )
        assert result.status_code == 200 and result.json()["artifact_sha256"] == "a" * 64
        assert paths == ["/v1/me", "/v1/tools/reconcile"]
        assert "server-secret" not in result.text


def test_rolling_config_refreshes_only_verified_synthetic_account(config):
    saved = json.loads(config.read_text())
    config.write_text(json.dumps({**saved, "rolling_dates": True}))
    (config.parent / "credentials.json").write_text(
        json.dumps({"user_id": "demo", "token": "synthetic-secret"})
    )
    calls = []
    metadata = {
        "version": "web-demo-v3",
        "timezone": "America/New_York",
        "start_date": "2026-10-28",
        "end_date": "2026-11-26",
        "token": "do-not-leak",
    }

    def upstream(request):
        calls.append((request.method, request.url.path))
        assert request.headers["authorization"] == "Bearer synthetic-secret"
        if request.url.path == "/v1/me":
            return httpx.Response(200, json={"id": "demo", "data_mode": "synthetic"})
        assert request.method == "POST" and request.url.path == "/v1/demo/refresh"
        return httpx.Response(200, json=metadata)

    with TestClient(
        create_app(config_path=config, local_session=True, transport=httpx.MockTransport(upstream))
    ) as web:
        response = web.get("/demo-config")
        assert response.status_code == 200
        assert response.json()["end_date"] == "2026-11-26"
        assert "token" not in response.json()
        assert calls == [("GET", "/v1/me"), ("POST", "/v1/demo/refresh")]
        # The internal refresh operation is not part of the browser proxy allowlist.
        assert web.post("/api/v1/demo/refresh").status_code == 404


@pytest.mark.parametrize(
    "identity", [{"id": "other", "data_mode": "synthetic"}, {"id": "demo", "data_mode": "personal"}]
)
def test_rolling_config_rejects_wrong_identity_before_any_mutation(config, identity):
    config.write_text(json.dumps({**json.loads(config.read_text()), "rolling_dates": True}))
    (config.parent / "credentials.json").write_text(
        json.dumps({"user_id": "demo", "token": "synthetic-secret"})
    )

    def upstream(request):
        assert request.method == "GET" and request.url.path == "/v1/me"
        return httpx.Response(200, json=identity)

    with TestClient(
        create_app(config_path=config, local_session=True, transport=httpx.MockTransport(upstream))
    ) as web:
        assert web.get("/demo-config").status_code == 503


@pytest.mark.parametrize("timeout", ["0", "1801", "nan", "bad"])
def test_invalid_upstream_timeout_fails_at_startup(monkeypatch, timeout):
    monkeypatch.setenv("HEALTHOPS_WEB_API_TIMEOUT_SECONDS", timeout)
    with pytest.raises(ValueError):
        create_app()


def test_cpu_timeout_is_explicit_and_default_is_unchanged(monkeypatch):
    monkeypatch.delenv("HEALTHOPS_WEB_API_TIMEOUT_SECONDS", raising=False)
    with TestClient(create_app()) as client:
        assert client.app.state.upstream.timeout.read == 150
    monkeypatch.setenv("HEALTHOPS_WEB_API_TIMEOUT_SECONDS", "1260")
    with TestClient(create_app()) as client:
        assert client.app.state.upstream.timeout.read == 1260
        assert client.app.state.upstream.timeout.connect == 5


@pytest.mark.parametrize("timeout,expected", [("150", 155000), ("1260", 1265000)])
def test_browser_deadline_tracks_gateway_and_cannot_be_overridden_by_metadata(
    config, monkeypatch, timeout, expected
):
    monkeypatch.setenv("HEALTHOPS_WEB_API_TIMEOUT_SECONDS", timeout)
    saved = json.loads(config.read_text())
    config.write_text(json.dumps({**saved, "request_timeout_ms": 1}))
    with client(config, lambda r: httpx.Response(500)) as web:
        assert web.get("/demo-config").json()["request_timeout_ms"] == expected


def test_public_journal_requires_cookie_and_compatible_api(config):
    (config.parent / "credentials.json").write_text(
        json.dumps({"token": "test-only-token", "user_id": "demo"})
    )
    calls = []

    def upstream(request):
        calls.append(request.url.path)
        assert request.url.path == "/v1/me"
        return httpx.Response(200, json={"id": "demo", "data_mode": "synthetic"})

    origin = "https://demo.example"
    app = create_app(
        config_path=config, transport=httpx.MockTransport(upstream), public_origin=origin
    )
    with TestClient(app, base_url=origin) as web:
        headers = {"Origin": origin, "Authorization": "Bearer public-synthetic-demo"}
        path = "/api/v1/journal/events?day=2026-11-30"
        assert web.get(path, headers=headers).status_code == 401
        assert not calls
        connected = web.post(
            "/demo-session", headers={"Origin": origin, "X-HealthOps-Demo": "connect"}
        )
        for flag in ("Secure", "HttpOnly", "SameSite=strict", "Path=/"):
            assert flag in connected.headers["set-cookie"]
        assert web.get(path, headers=headers).status_code == 503
        assert web.post("/api/v1/assistant/ask", headers=headers, json={}).status_code == 503
        assert calls == ["/v1/me"] * 3


def test_public_journal_allows_only_single_entry_changes_from_the_current_visitor(config):
    (config.parent / "credentials.json").write_text(
        json.dumps({"token": "synthetic-test-token", "user_id": "demo"})
    )
    origin = "https://demo.example"
    event = f"/v1/journal/events/{uuid4()}"
    edits = []

    def upstream(request):
        if request.url.path == "/v1/me":
            return httpx.Response(
                200,
                json={"id": "demo", "data_mode": "synthetic"},
                headers={"X-HealthOps-Visitor-Scope": "1"},
            )
        assert request.url.path == event
        edits.append(request)
        return httpx.Response(200, json={"ok": True})

    app = create_app(
        config_path=config, transport=httpx.MockTransport(upstream), public_origin=origin
    )
    with TestClient(app, base_url=origin) as web:
        auth = {"Authorization": "Bearer public-synthetic-demo"}
        same_origin = auth | {"Origin": origin}
        path = "/api" + event
        assert web.put(path, headers=same_origin, json={}).status_code == 401
        web.post(
            "/demo-session", headers={"Origin": origin, "X-HealthOps-Demo": "connect"}
        ).raise_for_status()
        for method in ("PUT", "DELETE"):
            assert web.request(method, path, headers=auth).status_code == 403
            assert (
                web.request(
                    method, path, headers=auth | {"Origin": "https://other.example"}
                ).status_code
                == 403
            )
        for method, unavailable in [
            ("POST", "/api/v1/journal/events"),
            ("DELETE", "/api/v1/journal/events"),
            ("PUT", "/api/v1/journal/events/no-id"),
            ("DELETE", path + "/extra"),
            ("GET", path),
            ("PATCH", path),
        ]:
            assert web.request(method, unavailable, headers=same_origin).status_code == 404
        assert not edits

        headers = same_origin | {
            "X-HealthOps-Demo-Visitor": "x" * 64,
            "X-HealthOps-Data-Kind": "personal",
        }
        fields = {"day": "2026-11-29", "kind": "meal", "note": "Noodles"}
        assert web.put(path + "?timezone=UTC", headers=headers, json=fields).is_success
        assert web.delete(path, headers=headers).is_success
        assert [r.method for r in edits] == ["PUT", "DELETE"]
        assert json.loads(edits[0].content) == fields and edits[0].url.params["timezone"] == "UTC"
        visitor = hashlib.sha256(web.cookies["__Host-healthops-visitor"].encode()).hexdigest()
        for request in edits:
            assert request.headers["X-HealthOps-Demo-Visitor"] == visitor
            assert request.headers["X-HealthOps-Data-Kind"] == "synthetic"
            assert request.headers["Authorization"] == "Bearer synthetic-test-token"


def test_agent_paths_keep_the_agents_token_and_never_add_the_demo_credential(config):
    (config.parent / "credentials.json").write_text(
        json.dumps({"token": "synthetic-secret", "user_id": "demo"})
    )
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": 1, "result": {}},
            headers={"Mcp-Future-Header": "kept", "Set-Cookie": "upstream=1"},
        )

    app = create_app(
        config_path=config,
        transport=httpx.MockTransport(handler),
        public_origin="https://demo.example",
    )
    with TestClient(app) as web:
        web.cookies.set("__Host-healthops-visitor", "a" * 64)
        response = web.post(
            "/mcp",
            # The routing headers of MCP 2026-07-28, as ChatGPT sends them; the API rejects a
            # request without Mcp-Method with 400.
            headers={
                "Authorization": "Bearer agent-oauth-token",
                "MCP-Protocol-Version": "2026-07-28",
                "Mcp-Method": "tools/call",
                "Mcp-Name": "daily_summary",
                "X-HealthOps-Demo-Visitor": "b" * 64,
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call"},
        )
    assert response.status_code == 200
    assert response.headers["mcp-future-header"] == "kept"
    assert "set-cookie" not in response.headers
    (upstream,) = seen
    assert upstream.url.path == "/mcp"
    assert upstream.headers["authorization"] == "Bearer agent-oauth-token"
    assert upstream.headers["mcp-protocol-version"] == "2026-07-28"
    assert upstream.headers["mcp-method"] == "tools/call"
    assert upstream.headers["mcp-name"] == "daily_summary"
    assert "cookie" not in upstream.headers
    assert "x-healthops-demo-visitor" not in upstream.headers
    assert b"synthetic-secret" not in json.dumps(dict(upstream.headers)).encode()


def test_oauth_redirects_and_the_consent_policy_pass_through(config):
    policy = "default-src 'none'; form-action 'self' https://chatgpt.example"

    def handler(request):
        if request.url.path == "/authorize":
            return httpx.Response(302, headers={"Location": "https://demo.example/oauth/consent"})
        return httpx.Response(
            200, text="<form></form>", headers={"Content-Security-Policy": policy}
        )

    with client(config, handler) as web:
        start = web.get("/authorize?client_id=c&state=s", follow_redirects=False)
        page = web.get("/oauth/consent?request=r")
        ui = web.get("/")
    assert start.status_code == 302
    assert start.headers["location"] == "https://demo.example/oauth/consent"
    assert page.headers["content-security-policy"] == policy
    assert "form-action 'self'" in ui.headers["content-security-policy"]  # the UI is unchanged


def test_method_not_allowed_keeps_the_allow_header(config):
    # The API answers GET /mcp with 405; HTTP requires the Allow header on that answer.
    with client(config, lambda r: httpx.Response(405, headers={"Allow": "POST"})) as web:
        response = web.get("/mcp")
    assert response.status_code == 405
    assert response.headers["allow"] == "POST"


def test_agent_request_size_is_bounded(config):
    with client(config, lambda r: httpx.Response(200)) as web:
        assert web.post("/mcp", content=b"x" * 1_048_577).status_code == 413
