"""OAuth 2.1 authorization server for MCP clients of the synthetic demo.

Hosted agents such as ChatGPT connect to a remote MCP server by discovering its OAuth
metadata, registering themselves (RFC 7591), sending the user to ``/authorize`` and exchanging
the returned code with PKCE at ``/token``. The MCP SDK implements those endpoints and their
validation; this module stores their state in PostgreSQL, so any API replica can serve any
step, and renders the consent page in between.

Consent grants one thing: the synthetic demo account's wearable records plus a private
journal created for this connection, so entries written by one connected agent are invisible
to the web demo's visitors and to every other connection. There is no login because the
account is synthetic; personal data never uses this flow.
"""

import asyncio
import hashlib
import html
import json
import secrets
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy import text

READ, WRITE = "healthops:read", "journal:write"
SCOPES = [READ, WRITE]
SCOPE_TEXT = {
    READ: "Read the synthetic demo account's wearable records and project documentation",
    WRITE: "Save and delete workout and meal entries in this connection's private journal",
}
CONSENT_PATH = "/oauth/consent"
ACCESS_SECONDS = 3600
REFRESH_DAYS = 7


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


class Provider:
    """Storage for the SDK's OAuth endpoints; every secret is random and stored hashed."""

    def __init__(self, session_factory, public_url: str, account_name: str):
        self.session_factory = session_factory
        self.public_url = public_url.rstrip("/")
        self.resource = self.public_url + "/mcp"
        self.account_name = account_name

    async def _run(self, sql, params, fetch="none"):
        def work():
            with self.session_factory() as session:
                result = session.execute(text(sql), params)
                rows = result.mappings().all() if fetch != "none" else None
                session.commit()
                return rows

        return await asyncio.to_thread(work)

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        rows = await self._run(
            "SELECT client_info FROM mcp_oauth_clients WHERE client_id=:id",
            {"id": client_id},
            "all",
        )
        return OAuthClientInformationFull.model_validate(rows[0]["client_info"]) if rows else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        await self._run(
            "INSERT INTO mcp_oauth_clients (client_id, client_info) VALUES (:id, :info)",
            {
                "id": client_info.client_id,
                "info": json.dumps(client_info.model_dump(mode="json", exclude_none=True)),
            },
        )

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams):
        """Record the validated request and send the browser to the consent page."""
        request = secrets.token_urlsafe(32)
        await self._run(
            "INSERT INTO mcp_oauth_grants (id, kind, secret_hash, client_id, params, expires_at) "
            "VALUES (:id, 'pending', :hash, :client, :params, :expires)",
            {
                "id": uuid4(),
                "hash": digest(request),
                "client": client.client_id,
                "params": params.model_dump_json(),
                "expires": _now() + timedelta(minutes=10),
            },
        )
        return f"{self.public_url}{CONSENT_PATH}?request={request}"

    async def load_authorization_code(self, client, authorization_code: str):
        rows = await self._run(
            "SELECT * FROM mcp_oauth_grants WHERE secret_hash=:hash AND kind='code' "
            "AND client_id=:client AND NOT used AND expires_at > now()",
            {"hash": digest(authorization_code), "client": client.client_id},
            "all",
        )
        if not rows:
            return None
        row = rows[0]
        params = AuthorizationParams.model_validate(row["params"])
        return AuthorizationCode(
            code=authorization_code,
            scopes=params.scopes or SCOPES,
            expires_at=row["expires_at"].timestamp(),
            client_id=client.client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource or self.resource,
            subject=f"{row['user_id']}:{row['owner_id']}",
        )

    async def _issue(self, client_id, subject, scopes, resource, family=None) -> OAuthToken:
        user, owner = subject.split(":")
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        family = family or uuid4()
        sql = (
            "INSERT INTO mcp_oauth_tokens (token_hash, kind, family, client_id, user_id, "
            "owner_id, scopes, resource, expires_at) VALUES (:hash, :kind, :family, :client, "
            ":user, :owner, :scopes, :resource, :expires)"
        )
        common = dict(
            family=family,
            client=client_id,
            user=user,
            owner=owner,
            scopes=json.dumps(scopes),
            resource=resource,
        )
        await self._run(
            sql,
            common
            | dict(
                hash=digest(access),
                kind="access",
                expires=_now() + timedelta(seconds=ACCESS_SECONDS),
            ),
        )
        await self._run(
            sql,
            common
            | dict(
                hash=digest(refresh), kind="refresh", expires=_now() + timedelta(days=REFRESH_DAYS)
            ),
        )
        return OAuthToken(
            access_token=access,
            expires_in=ACCESS_SECONDS,
            scope=" ".join(scopes),
            refresh_token=refresh,
        )

    async def exchange_authorization_code(self, client, authorization_code) -> OAuthToken:
        # Single use, enforced atomically even when two replicas race on the same code.
        used = await self._run(
            "UPDATE mcp_oauth_grants SET used=true WHERE secret_hash=:hash AND NOT used "
            "RETURNING id",
            {"hash": digest(authorization_code.code)},
            "all",
        )
        if not used:
            raise TokenError("invalid_grant", "authorization code already used")
        return await self._issue(
            client.client_id,
            authorization_code.subject,
            authorization_code.scopes,
            authorization_code.resource,
        )

    async def _token(self, token: str, kind: str):
        rows = await self._run(
            "SELECT * FROM mcp_oauth_tokens WHERE token_hash=:hash AND kind=:kind "
            "AND NOT revoked AND expires_at > now()",
            {"hash": digest(token), "kind": kind},
            "all",
        )
        return rows[0] if rows else None

    async def load_refresh_token(self, client, refresh_token: str):
        row = await self._token(refresh_token, "refresh")
        if row is None or row["client_id"] != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=row["client_id"],
            scopes=row["scopes"],
            expires_at=int(row["expires_at"].timestamp()),
            resource=row["resource"],
            subject=f"{row['user_id']}:{row['owner_id']}",
        )

    async def exchange_refresh_token(self, client, refresh_token, scopes) -> OAuthToken:
        row = await self._token(refresh_token.token, "refresh")
        if row is None:
            raise TokenError("invalid_grant", "refresh token is no longer valid")
        await self._run(  # rotate: the old pair stops working
            "UPDATE mcp_oauth_tokens SET revoked=true WHERE family=:family",
            {"family": row["family"]},
        )
        granted = [s for s in (scopes or refresh_token.scopes) if s in refresh_token.scopes]
        return await self._issue(
            client.client_id, refresh_token.subject, granted, refresh_token.resource
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        """OAuth access tokens, and HealthOps API tokens for header-configured clients."""
        row = await self._token(token, "access")
        if row is not None and row["resource"] in (None, self.resource):
            return AccessToken(
                token=token,
                client_id=row["client_id"],
                scopes=row["scopes"],
                expires_at=int(row["expires_at"].timestamp()),
                resource=row["resource"],
                subject=str(row["user_id"]),
                claims={"owner": str(row["owner_id"])},
            )
        if row is not None:
            return None  # an OAuth token issued for another resource
        user = await asyncio.to_thread(self._api_token_user, token)
        if user is None:
            return None
        return AccessToken(
            token=token,
            client_id="healthops-api-token",
            scopes=SCOPES,
            expires_at=int(time.time()) + 300,
            subject=str(user),
            claims={"owner": str(user)},
        )

    def _api_token_user(self, token):
        from fastapi.security import HTTPAuthorizationCredentials

        from healthops.auth import current_user

        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        with self.session_factory() as session:
            try:
                return current_user(session, credentials).id
            except HTTPException:
                return None

    async def revoke_token(self, token) -> None:
        await self._run(
            "UPDATE mcp_oauth_tokens SET revoked=true WHERE family IN "
            "(SELECT family FROM mcp_oauth_tokens WHERE token_hash=:hash)",
            {"hash": digest(token.token)},
        )


def consent_router(provider: Provider) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    async def pending(request_secret: str):
        rows = await provider._run(
            "SELECT g.id, g.params, c.client_info FROM mcp_oauth_grants g "
            "JOIN mcp_oauth_clients c USING (client_id) WHERE g.secret_hash=:hash "
            "AND g.kind='pending' AND NOT g.used AND g.expires_at > now()",
            {"hash": digest(request_secret)},
            "all",
        )
        if not rows or len(request_secret) > 100:
            raise HTTPException(400, "This connection request expired. Start again from the app.")
        row = rows[0]
        return row, AuthorizationParams.model_validate(row["params"])

    def headers(redirect_uri) -> dict:
        parsed = urlparse(str(redirect_uri))
        target = f"{parsed.scheme}://{parsed.netloc}"
        # The form posts here, then redirects to the client's registered callback.
        return {
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
            f"form-action 'self' {target}; frame-ancestors 'none'; base-uri 'none'",
            "X-Frame-Options": "DENY",
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        }

    @router.get(CONSENT_PATH, response_class=HTMLResponse)
    async def consent(request: str):
        row, params = await pending(request)
        client = row["client_info"]
        name = html.escape(client.get("client_name") or "An MCP client")
        target = html.escape(urlparse(str(params.redirect_uri)).netloc)
        scopes = "".join(
            f"<li>{html.escape(SCOPE_TEXT[s])}</li>"
            for s in (params.scopes or SCOPES)
            if s in SCOPE_TEXT
        )
        body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Connect to HealthOps</title><style>
body{{font:16px system-ui,sans-serif;max-width:34rem;margin:3rem auto;padding:0 1rem;color:#1f2937}}
.card{{border:1px solid #d1d5db;border-radius:12px;padding:1.5rem}}
button{{font:inherit;padding:.6rem 1.2rem;border-radius:8px;border:1px solid #9ca3af}}
.allow{{background:#1d4ed8;color:#fff;border-color:#1d4ed8}} small{{color:#6b7280}}
</style></head><body><div class="card">
<h1>Connect {name} to HealthOps</h1>
<p>{name} asks to use the <strong>synthetic HealthOps demo</strong>. The data was generated
for the demo; it belongs to no real person.</p>
<ul>{scopes}</ul>
<p><small>After you allow, you return to {target}. Journal entries from this connection are
private to it. You can disconnect in {name} at any time.</small></p>
<form method="post" action="{CONSENT_PATH}">
<input type="hidden" name="request" value="{html.escape(request)}">
<button class="allow" name="decision" value="allow">Allow</button>
<button name="decision" value="deny">Deny</button>
</form></div></body></html>"""
        return HTMLResponse(body, headers=headers(params.redirect_uri))

    @router.post(CONSENT_PATH)
    async def decide(request: str = Form(...), decision: str = Form(...)):
        row, params = await pending(request)
        if decision != "allow":
            await provider._run(
                "UPDATE mcp_oauth_grants SET used=true WHERE id=:id", {"id": row["id"]}
            )
            target = construct_redirect_uri(
                str(params.redirect_uri), error="access_denied", state=params.state
            )
            return RedirectResponse(target, 303, headers=headers(params.redirect_uri))
        accounts = await provider._run(
            "SELECT id FROM users WHERE display_name=:name", {"name": provider.account_name}, "all"
        )
        if len(accounts) != 1:
            raise HTTPException(503, "The synthetic demo account is not initialized.")
        account = accounts[0]["id"]
        owner = uuid5(account, f"mcp-journal:{row['id']}")
        await provider._run(
            "INSERT INTO users (id, display_name) VALUES (:id, 'MCP connection') "
            "ON CONFLICT (id) DO NOTHING",
            {"id": owner},
        )
        code = secrets.token_urlsafe(32)
        updated = await provider._run(
            "UPDATE mcp_oauth_grants SET kind='code', secret_hash=:hash, user_id=:user, "
            "owner_id=:owner, expires_at=:expires WHERE id=:id AND kind='pending' AND NOT used "
            "RETURNING id",
            {
                "hash": digest(code),
                "user": account,
                "owner": owner,
                "expires": _now() + timedelta(minutes=5),
                "id": row["id"],
            },
            "all",
        )
        if not updated:
            raise HTTPException(400, "This connection request was already answered.")
        target = construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
        return RedirectResponse(target, 303, headers=headers(params.redirect_uri))

    return router


def owner_of(token: AccessToken) -> UUID:
    return UUID((token.claims or {})["owner"])
