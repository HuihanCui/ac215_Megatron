import json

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
        assert "Meet your demo account" in response.text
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
