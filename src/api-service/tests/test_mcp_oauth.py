"""OAuth 2.1 for MCP end to end, as a hosted client such as ChatGPT performs it.

Discovery, dynamic registration, consent, authorization code with PKCE, MCP calls with the
issued token, a private journal per connection, refresh rotation and revocation, all against
the running API and its PostgreSQL storage.
"""

import base64
import hashlib
import secrets
import socket
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx2
import pytest
from sqlalchemy.orm import Session
from test_mcp_server import call, serve, session_calls

from healthops.config import Settings
from healthops.main import create_app
from healthops.models import User
from healthops.repository import ingest_batch
from healthops.schemas import Metric

CALLBACK = "https://client.example/callback"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def demo(migrated_database, engine):
    """A running synthetic deployment whose MCP server is also an OAuth server."""
    from test_journal_banks_live import reading

    name = f"Synthetic web demo {uuid4().hex[:8]}"
    with Session(engine) as session:
        account = User(display_name=name)
        session.add(account)
        session.flush()
        today = date.today()
        rows = [
            reading("healthkit", Metric.STEPS, today - timedelta(days=d), 5000 + 100 * d)
            for d in range(1, 8)
        ]
        ingest_batch(session, account.id, rows)
        session.commit()
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        mcp_public_url=base,
        mcp_oauth_account_name=name,
    )
    with serve(create_app(settings), port=port) as url:
        assert url == base
        yield base


def register(base, name="Synthetic ChatGPT"):
    response = httpx2.post(
        base + "/register",
        json={
            "client_name": name,
            "redirect_uris": [CALLBACK],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": "healthops:read journal:write",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["client_id"]


def authorize(base, client_id, decision="allow"):
    """Run /authorize and the consent page; return (code or error, verifier)."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    params = dict(
        response_type="code",
        client_id=client_id,
        redirect_uri=CALLBACK,
        code_challenge=challenge.decode().rstrip("="),
        code_challenge_method="S256",
        state="synthetic-state",
        scope="healthops:read journal:write",
        resource=base + "/mcp",
    )
    start = httpx2.get(base + "/authorize", params=params)
    assert start.status_code in (302, 307), start.text
    consent_url = start.headers["location"]
    assert consent_url.startswith(base + "/oauth/consent?request=")
    page = httpx2.get(consent_url)
    assert page.status_code == 200 and "Synthetic ChatGPT" in page.text
    assert "form-action 'self' https://client.example" in page.headers["content-security-policy"]
    request = parse_qs(urlparse(consent_url).query)["request"][0]
    answer = httpx2.post(base + "/oauth/consent", data=dict(request=request, decision=decision))
    assert answer.status_code == 303
    back = urlparse(answer.headers["location"])
    assert f"{back.scheme}://{back.netloc}{back.path}" == CALLBACK
    query = parse_qs(back.query)
    assert query["state"] == ["synthetic-state"]
    return (query.get("code") or query.get("error"))[0], verifier


def exchange(base, client_id, code, verifier):
    return httpx2.post(
        base + "/token",
        data=dict(
            grant_type="authorization_code",
            code=code,
            redirect_uri=CALLBACK,
            client_id=client_id,
            code_verifier=verifier,
            resource=base + "/mcp",
        ),
    )


def connect(base):
    client_id = register(base)
    code, verifier = authorize(base, client_id)
    response = exchange(base, client_id, code, verifier)
    assert response.status_code == 200, response.text
    return client_id, response.json()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_discovery_points_clients_to_this_authorization_server(demo):
    resource = httpx2.get(demo + "/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == demo + "/mcp"
    assert resource["authorization_servers"] == [demo]
    server = httpx2.get(demo + "/.well-known/oauth-authorization-server").json()
    assert server["registration_endpoint"] == demo + "/register"
    assert "S256" in server["code_challenge_methods_supported"]
    unauthenticated = httpx2.post(demo + "/mcp", json={"jsonrpc": "2.0", "id": 1})
    assert unauthenticated.status_code == 401
    assert "resource_metadata=" in unauthenticated.headers["www-authenticate"]


def test_connection_reads_records_and_writes_a_private_journal(demo):
    _, first = connect(demo)
    _, second = connect(demo)
    yesterday = str(date.today() - timedelta(days=1))
    week = dict(start_date=str(date.today() - timedelta(days=7)), end_date=yesterday)

    async def write_and_read(session):
        saved = await call(
            session,
            "log_journal_entries",
            entries=[
                dict(kind="workout", day=yesterday, note="lat pulldowns 3x10"),
                dict(kind="meal", day=yesterday, note="synthetic oatmeal"),
            ],
        )
        return saved, await call(session, "read_journal_day", day=yesterday)

    async def read_only(session):
        return (
            await call(session, "read_journal_day", day=yesterday),
            await call(
                session, "verify_claim", metric="steps", statistic="days_with_data", value=7, **week
            ),
        )

    _, (saved, journal) = session_calls(demo, bearer(first["access_token"]), write_and_read)
    _, (other_journal, claim) = session_calls(demo, bearer(second["access_token"]), read_only)
    assert [e["activity"] for e in saved["saved"]] == ["lat_pulldown", "unknown"]
    assert {e["note"] for e in journal["entries"]} == {"lat pulldowns 3x10", "synthetic oatmeal"}
    assert other_journal["entries"] == []  # each connection has its own journal
    assert claim["verdict"] == "supported"  # both read the same synthetic wearable records

    async def undo(session):
        entry = saved["saved"][0]["id"]
        return (
            await call(session, "delete_journal_entry", entry_id=entry),
            await call(session, "read_journal_day", day=yesterday),
        )

    _, (deleted, after) = session_calls(demo, bearer(first["access_token"]), undo)
    assert deleted == {"deleted": 1}
    assert [e["note"] for e in after["entries"]] == ["synthetic oatmeal"]


def test_codes_are_single_use_and_bound_to_the_pkce_verifier(demo):
    client_id = register(demo)
    code, verifier = authorize(demo, client_id)
    assert exchange(demo, client_id, code, "a-different-verifier").status_code == 400
    code, verifier = authorize(demo, client_id)
    assert exchange(demo, client_id, code, verifier).status_code == 200
    replay = exchange(demo, client_id, code, verifier)
    assert replay.status_code == 400 and replay.json()["error"] == "invalid_grant"


def test_denied_consent_returns_an_error_and_no_code(demo):
    error, _ = authorize(demo, register(demo), decision="deny")
    assert error == "access_denied"


def test_refresh_rotates_and_revocation_disconnects(demo):
    client_id, tokens = connect(demo)
    refreshed = httpx2.post(
        demo + "/token",
        data=dict(
            grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id
        ),
    )
    assert refreshed.status_code == 200, refreshed.text
    new = refreshed.json()

    def status(token):
        return httpx2.post(
            demo + "/mcp",
            headers=bearer(token) | {"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        ).status_code

    assert status(tokens["access_token"]) == 401  # the old pair stopped working
    assert status(new["access_token"]) == 200
    # MCP SDK 2.3 validates client_secret as a present (possibly empty) form field even for
    # public clients, so a public client sends it empty.
    revoked = httpx2.post(
        demo + "/revoke",
        data=dict(token=new["refresh_token"], client_id=client_id, client_secret=""),
    )
    assert revoked.status_code == 200
    assert status(new["access_token"]) == 401  # revoking either token revokes the family


def test_api_tokens_still_work_alongside_oauth(demo, credentials):
    _, tools = session_calls(demo, credentials[0], lambda s: s.list_tools())
    assert len(tools.tools) == 11
