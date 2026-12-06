# MS4 CPU bootstrap verification, 2026-11-28

## Observed scope

The CPU overlay started from **empty model volumes**, downloaded about 10.25 GB of pinned
artifacts from a temporary loopback-only mirror, verified every file, and served a real
synthetic question. The existing synthetic account/database was reused. This is not an
anonymous public-release download test or a completely fresh database installation.
No host Ollama was used for inference; its existing files supplied the test mirror's bytes.
No cloud resource, personal database, repository visibility change or public upload was used.

| Item | Observation |
|---|---|
| Host | Apple Silicon Mac, 48 GiB RAM |
| Docker | 8 virtual CPUs; memory increased from 4 GiB to 16 GiB |
| Model server | Pinned Ollama 0.35.1 Linux ARM64 container |
| Routing | `qwen3:8b`, Q4_K_M; `ollama ps` reported 100% CPU, context 8192 |
| Writer | `healthops-writer-focused16-step32:q4_K_M`; 100% CPU, context 14336 from model parameters |
| Reconciliation | Accepted `aa0ade6eaac5c5c8...` checkpoint; matching artifact identity and non-null q50 |
| Question | Resting-heart-rate change, 2026-11-22 through 2026-11-28 |
| Result | `answered`, `complete`, `narrative_status=generated`, two evidence cards |
| API time | 192,391.855 ms, one sequential question |

The first Writer call took about 73 seconds at the Ollama HTTP boundary. Inference-server
logs reported 64,173.70 ms prompt evaluation and 2,920.25 ms generation for 4,450 input and
53 generated tokens. An additional Writer call followed, taking about 10.4 seconds. These
are observed stages of this request, not a framework benchmark or a general latency guarantee.
The ordinary API/gateway timeout defaults remain unchanged; only the CPU Compose overlay
opts into longer limits.

## Verification boundaries

- 211 API boundary tests, including 12 artifact-downloader tests: tiny synthetic bytes check
  successful assembly/reuse, corruption, truncation, oversize, retry, confinement and ordering.
- 48 narrative tests retain Writer validation and failure behavior.
- 134 repository/script tests include the CPU Compose isolation and exact artifact pins.
- 53 gateway tests include ordinary versus explicit CPU timeout behavior and invalid limits.
- Public-content policy, changed Python lint/format and whitespace checks pass.

The real-model smoke executed inside the web container using
`scripts/smoke_web_demo.py`; it required the original Step 32 identity and a generated answer,
not a fallback. Local summaries/logs remain ignored. No application changes were committed
or pushed during this verification.

## Remaining distribution gate

The owner prefers a release in the existing repository, which is currently private.
MS1-MS5 pages do not explicitly require a private repository. However, the course homepage's
Academic Honesty section prohibits sharing solutions before submission; applicability to
this team-selected project needs clarification before public visibility is changed.
Team approval, artifact publication and anonymous download verification remain outstanding.
The downloader's release URLs are prepared but not yet publicly available.

A second startup succeeded with the temporary mirror stopped and no mirror override.
All 14 complete cached artifacts were verified and reused; the synthetic initializer reported
259 duplicates and zero inserted records. The second startup skipped the model smoke
explicitly, because the preceding CPU smoke already supplied the real-model evidence.
