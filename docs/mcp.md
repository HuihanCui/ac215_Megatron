# MCP server

HealthOps exposes its record tools through the [Model Context Protocol](https://modelcontextprotocol.io)
(MCP), so an agent the user already works with can read and check HealthOps data and keep a
journal. The client's own model plans the steps and writes the answer; HealthOps supplies
bounded, verified results. The server lives in the API process:
[`healthops/mcp_server.py`](../src/api-service/healthops/mcp_server.py), with OAuth in
[`healthops/mcp_oauth.py`](../src/api-service/healthops/mcp_oauth.py).

## Endpoint and identity

`POST /mcp` speaks MCP over Streamable HTTP in stateless mode with JSON responses. Each request
is complete on its own, so any API replica can answer it without session affinity. Both
protocol eras are served:

- **MCP 2026-07-28**, which ChatGPT uses: no handshake; every request carries its protocol
  version and client capabilities in `params._meta` and repeats its method in the `Mcp-Method`
  header (and the tool name in `Mcp-Name` for `tools/call`). A request whose headers are missing
  or disagree with its body is rejected with 400.
- **The initialize handshake** (versions 2024-11-05 to 2025-11-25), used by most other clients.

The server never sends messages of its own: `GET /mcp` answers 405 instead of opening a stream,
and neither era advertises change notifications (`listChanged: false`), so no client waits on a
stream the web gateway could not relay.

Every request carries `Authorization: Bearer <token>`; the token decides whose records are read
and whose journal is written, and no tool takes a user argument. There are two kinds of token:

- **OAuth access tokens**, for hosted agents such as ChatGPT. On a synthetic deployment with
  `HEALTHOPS_MCP_PUBLIC_URL` set to its public HTTPS origin, the server is also an OAuth 2.1
  authorization server (below).
- **HealthOps API tokens** (`healthops create-user` or `healthops issue-token`), for clients that
  accept a configured header, such as Claude Code or Cursor. They read and write the token
  holder's own data.

The server is on by default for development and synthetic data. With
`HEALTHOPS_DATA_MODE=personal` it stays off unless `HEALTHOPS_MCP_ALLOW_PERSONAL_DATA=true`,
because tool results reach the client's model provider. OAuth is offered only on synthetic
deployments. `HEALTHOPS_MCP_ENABLED=false` turns everything off.

## OAuth for hosted agents

The flow follows the MCP authorization specification; the MCP Python SDK implements the
endpoints and their validation, and HealthOps stores their state in PostgreSQL (migration
`0009`), so any replica can serve any step.

1. An unauthenticated request to `/mcp` gets 401 with a `resource_metadata` link.
   `/.well-known/oauth-protected-resource/mcp` names the authorization server, and
   `/.well-known/oauth-authorization-server` lists its endpoints.
2. The agent registers itself at `/register` (dynamic client registration, RFC 7591).
3. The agent sends the person to `/authorize` with a PKCE challenge. The server records the
   request and shows `/oauth/consent`: the client's name, the synthetic nature of the data and
   the two scopes in plain words, with Allow and Deny.
4. On Allow, the server binds the grant to the synthetic demo account (`Synthetic web demo`)
   and creates a **private journal for this connection**, then redirects to the agent's
   registered callback with a single-use code valid for five minutes.
5. The agent exchanges the code and its PKCE verifier at `/token` for an access token (one
   hour) and a refresh token (seven days). Refreshing rotates both and revokes the old pair;
   `/revoke` on either token revokes the pair.

Codes, consent requests and tokens are random and stored only as SHA-256 hashes. Scopes are
`healthops:read` (required for every tool) and `journal:write` (the two write tools). The
consent page's Content-Security-Policy allows its form to post only to itself and then to the
agent's own callback origin.

## Tools

| Tool | Returns | Scope | Model calls |
| --- | --- | --- | --- |
| `availability` | Which metrics have records in a window, per channel | read | none |
| `daily_summary` | One value per local day for a metric, per channel, with warnings | read | none |
| `period_comparison` | Baseline versus current window for a metric, per channel | read | none |
| `reconcile_devices` | Model estimate of one day's value from both channels, with an interval | read | local reconciliation model |
| `lookup_reference` | Quoted excerpts from HealthOps documentation | read | local embeddings |
| `read_journal_day` | Logged workouts and meals for one day, with body regions | read | none |
| `verify_claim` | Whether a stated number (mean, total, min, max, latest, days with data) matches the records, per channel | read | none |
| `verify_trend` | Whether a stated direction of change between two windows matches the records | read | none |
| `ask_healthops` | The HealthOps assistant's verified answer and evidence cards; returns `conversation_id` and `conversation_version` when it asks a clarifying question, which the next call passes back | read | Gemini; shares the assistant's per-user rate limit |
| `log_journal_entries` | Saves up to ten reported workouts or meals; maps workouts to the exercise catalog and body regions | write | none |
| `delete_journal_entry` | Deletes one entry by id, for example to undo a wrong log | write | none |

The read tools return the same bounded results the internal assistant's model receives, built
by the shared [`Toolbox`](../src/api-service/healthops/assistant/toolbox.py). Channels are never
merged: when Apple Health and Google Health disagree, `verify_claim` reports `mixed` with each
channel's observed value. The write tools carry MCP annotations (`readOnlyHint: false`; delete
is `destructiveHint: true`) so hosts can ask the person before calling them, accept only local
days within the last 93 days and catalogued activities, and write only to the token's journal.

## Connecting a client

**ChatGPT and other hosted agents.** In the agent's connector settings, add a remote MCP server
with the URL `https://<public origin>/mcp` and OAuth authentication. The agent registers, opens
the HealthOps consent page, and connects after Allow. The web gateway forwards `/mcp`, the
discovery documents and the OAuth endpoints to the API with the agent's own Authorization
header and every `Mcp-*` header in both directions; it never adds the demo credential or
browser cookies ([`web/main.py`](../src/web-frontend/web/main.py)).

**Claude Code and header-based clients.**

```bash
claude mcp add --transport http healthops http://127.0.0.1:8000/mcp --header "Authorization: Bearer $HEALTHOPS_TOKEN"
```

A typical session asks `availability`, reads `daily_summary` or `period_comparison`, checks each
number with `verify_claim` or `verify_trend` before answering, and logs a reported workout with
`log_journal_entries` after the person confirms.

## Deployment status

The GKE showcase behind the README's link and QR code has run the MCP release since the
[first continuous-delivery release](evidence/cd-first-release-20261206.md) and serves OAuth at
`https://8-232-168-238.sslip.io/mcp` with all eleven tools. OAuth needs
`HEALTHOPS_MCP_PUBLIC_URL` in the API's configuration. The renderer writes it at bootstrap, but
a release replaces only images (the deploy identity can read the configuration, not change it),
and this cluster was bootstrapped before MCP existed, so an operator added the setting and
restarted the API after the release. With tracing on, an MCP request appears in Cloud Trace as
`POST /mcp` with one `mcp_<tool>` stage per tool call.

The earlier classroom demo (a Cloud Run entry point in front of a VM that is started for
class sessions) served MCP with OAuth at
`https://healthops-classroom-799925593771.us-central1.run.app/mcp` from 2026-12-06
([record](evidence/classroom-update-20261206.md)). Its classroom override removed
`ask_healthops`, because the classroom capped Gemini use with a shared question allowance; the
other ten tools were available, and ChatGPT connected and listed them after the
[routing-header fix](evidence/classroom-update-20261206.md#follow-up-chatgpt-connected-but-found-no-tools).

## Tests

- [`tests/test_mcp_server.py`](../src/api-service/tests/test_mcp_server.py) starts the API with
  uvicorn and uses the official MCP Python client over HTTP: discovery and annotations, both
  protocol eras (the 2026-07-28 client stays on 2026-07-28 rather than falling back), `GET`
  answered with 405 at once, refusal of bad tokens, the data and verification tools, isolation
  between tokens, `ask_healthops` with its rate limit and a clarification answered in a second
  call, writes, and the personal-data opt-in.
- [`tests/test_mcp_oauth.py`](../src/api-service/tests/test_mcp_oauth.py) performs the hosted
  client's flow: discovery, registration, consent, PKCE (a wrong verifier and a replayed code
  fail), denial, private journals per connection, refresh rotation, revocation, and API tokens
  working alongside OAuth.
- [`tests/test_gateway.py`](../src/web-frontend/tests/test_gateway.py) checks that agent paths
  keep the agent's token and MCP's routing headers, never receive the demo credential, cookies
  or the visitor header, pass OAuth redirects and the consent page's policy through, and bound
  request size.
