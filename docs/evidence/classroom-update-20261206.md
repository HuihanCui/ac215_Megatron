# Classroom demo updated to the MCP release: 2026-12-06

The QR-code classroom demo now runs commit `2d568c4` (milestone5, CI passed), including the MCP
server with OAuth for hosted agents. Synthetic data only.

## Stack

The public URL is a Cloud Run service (`healthops-classroom`, nginx) that forwards every path to
the web gateway on VM `healthops-classroom-dec26` (us-central1-a). The VM runs three containers:
`demo-web` (gateway), `demo-api` and `demo-db` (PostgreSQL with pgvector). The edge already
forwarded `/mcp`, the discovery documents and the OAuth endpoints, and its 20 KB request limit
covers MCP requests, so it was not changed.

| | Before | After |
| --- | --- | --- |
| API image | built from `27bb3bf` | `healthops-class-api:2d568c4…` (same build arguments: reconciliation runtime and bundled v0.3 model) |
| Web image | `apple-label-1202` | `healthops-class-web:2d568c4…` |
| Database schema | `0008` | `0009` (adds the MCP OAuth tables only) |
| New setting | none | `HEALTHOPS_MCP_PUBLIC_URL=https://healthops-classroom-799925593771.us-central1.run.app` |

The VM's classroom override (`classroom.py`, not part of the repository) still caps assistant
questions with a shared allowance of 650. It now also removes the `ask_healthops` MCP tool,
which would call Gemini outside that allowance. Hosted agents get the data, verification and
journal tools, which make no model calls.

## Procedure

1. Back up the database with `pg_dump` and copy the override file.
2. Check out `2d568c4` in the VM's repository clone and build both images there.
3. Run `alembic upgrade head` with the new API image.
4. Stop each old container, rename it `*-before-2d568c4`, and start the new one with the same
   network, user, environment file, mounts and command plus the new setting. The API became
   ready after 10 s and the gateway after 3 s.

## Verification through the public URL

- The web page, `/demo-config` and `/health/ready` answered 200; the page showed the rolling
  synthetic window ending 2026-12-06.
- The release check sent one assistant question through the gateway: real Gemini answer, two
  evidence cards, 1.86 s.
- A scripted hosted client performed the OAuth flow at the public origin: 401 with a
  `resource_metadata` link, discovery documents at the run.app origin, dynamic registration,
  consent page, code, PKCE token exchange. With the token it listed 10 tools (no
  `ask_healthops`), read both channels' steps, logged a workout, read it back from the
  connection's private journal and deleted it.

## Follow-up: ChatGPT connected but found no tools

The same day, a ChatGPT connector pointed at the public `/mcp` URL completed OAuth (dynamic
registration, consent, token exchange) and then reported that no tools were available.

- **Observation.** The edge's request log shows ChatGPT's MCP client (`openai-mcp/1.0.0`) sending
  one authenticated `POST /mcp` right after the token exchange, answered with 400. No request
  from ChatGPT reached the MCP transport's handshake-era code path.
- **Cause.** ChatGPT speaks MCP 2026-07-28, which requires an `Mcp-Method` header on every
  request. The web gateway forwarded only a fixed list of headers that predated that revision,
  so it dropped `Mcp-Method`, and the MCP SDK rejected the request (`-32020`, header does not
  match the body's method).
- **Reproduction.** With a synthetic OAuth client, the same 2026-07-28 `tools/list` request sent
  through the public URL returned 400; sent directly to the API on the VM with `Mcp-Method`, it
  returned 200 and the tool list, and without the header it returned the same 400.
- **Fix.** The gateway now forwards every `Mcp-*` header in both directions. Two related gaps
  found while probing were closed in the API: `GET /mcp` answers 405 instead of holding an empty
  stream open until the edge returns 502 (observed after 47 and 63 s), and the server no longer
  advertises change notifications in the 2026-07-28 era, so clients do not open a stream the
  gateway cannot relay.

## Rollback

The previous containers and images remain on the VM. Restoring them takes four commands; the
added tables are ignored by the previous code, so no schema downgrade is needed.

```bash
sudo docker stop demo-api demo-web && sudo docker rm demo-api demo-web
sudo docker rename demo-api-before-2d568c4 demo-api && sudo docker rename demo-web-before-2d568c4 demo-web
sudo cp -p /opt/healthops-demo/classroom.py.before-2d568c4 /opt/healthops-demo/classroom.py
sudo docker start demo-api demo-web
```

## Limits

- Consent needs no login because the account is synthetic; anyone with the URL can connect an
  agent and write to that connection's private journal. The demo edge closes after December.
- Cloud Trace export is not configured on this VM; it is on the GKE deployment.
