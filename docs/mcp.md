# MCP server

HealthOps exposes its record tools through the [Model Context Protocol](https://modelcontextprotocol.io)
(MCP), so an agent the user already works with can read and check HealthOps data. The client's
own model plans the steps and writes the answer; HealthOps supplies bounded, verified results.
The server lives in the API process: [`healthops/mcp_server.py`](../src/api-service/healthops/mcp_server.py).

## Endpoint and identity

- `POST /mcp` speaks MCP over Streamable HTTP in stateless mode with JSON responses. Each
  request is complete on its own, so any API replica can answer it without session affinity.
- Every request needs `Authorization: Bearer <HealthOps API token>`, the same token the iOS
  app and REST API use. Without a valid token the server answers 401 before MCP parses the
  body. The token selects whose records are read; no tool takes a user argument.
- The OAuth login flow that some hosted chat products require for remote servers is not
  implemented; clients that accept a configured header can connect.
- The server is on by default for development and synthetic data. With `HEALTHOPS_DATA_MODE=personal`
  it stays off unless `HEALTHOPS_MCP_ALLOW_PERSONAL_DATA=true`, because tool results reach the
  client's model provider. `HEALTHOPS_MCP_ENABLED=false` turns it off everywhere.

## Tools

All tools are read-only and say so in their MCP annotations.

| Tool | Returns | Model calls |
| --- | --- | --- |
| `availability` | Which metrics have records in a window, per channel | none |
| `daily_summary` | One value per local day for a metric, per channel, with warnings | none |
| `period_comparison` | Baseline versus current window for a metric, per channel | none |
| `reconcile_devices` | Model estimate of one day's value from both channels, with an interval | none (local reconciliation model) |
| `lookup_reference` | Quoted excerpts from HealthOps documentation | none (local embeddings) |
| `read_journal_day` | Logged workouts and meals for one day, with body regions | none |
| `verify_claim` | Whether a stated number (mean, total, min, max, latest, days with data) matches the records, per channel | none |
| `verify_trend` | Whether a stated direction of change between two windows matches the records | none |
| `ask_healthops` | The HealthOps assistant's verified answer and evidence cards | Gemini; shares the assistant's per-user rate limit |

The data tools return the same bounded results the internal assistant's model receives, built
by the shared [`Toolbox`](../src/api-service/healthops/assistant/toolbox.py). Channels are never
merged: when Apple Health and Google Health disagree, `verify_claim` reports `mixed` with each
channel's observed value instead of choosing one. Journal writes are not exposed; adding them
would need explicit user confirmation for every write.

## Connecting a client

Issue a token with `healthops create-user` or `healthops issue-token` (the command writes it
to a credential file and never prints it); `scripts/seed_synthetic_user.py` loads synthetic
history for that account. Then register the server in a client that supports Streamable HTTP
with headers. For Claude Code:

```bash
claude mcp add --transport http healthops http://127.0.0.1:8000/mcp --header "Authorization: Bearer $HEALTHOPS_TOKEN"
```

Other clients take the same URL and header in their MCP configuration. A typical session asks
`availability`, reads `daily_summary` or `period_comparison`, and checks each number with
`verify_claim` or `verify_trend` before answering.

## Deployment status

The endpoint runs wherever the API runs. The public GKE showcase does not route `/mcp` yet: its
gateway forwards only browser paths and keeps the shared synthetic token server-side, so public
MCP access needs per-visitor tokens first. Requests to `/mcp` appear in Cloud Trace as
`POST /mcp` with one `mcp_<tool>` stage per tool call.

## Tests

[`tests/test_mcp_server.py`](../src/api-service/tests/test_mcp_server.py) starts the API with
uvicorn and connects with the official MCP Python client over HTTP. It checks tool discovery and
annotations, refusal of missing and invalid tokens, the data tools, `verify_claim` and
`verify_trend` verdicts on seeded synthetic steps (supported, contradicted, mixed), isolation
between two tokens, `ask_healthops` through the assistant and its rate limit, and the
personal-data opt-in.
