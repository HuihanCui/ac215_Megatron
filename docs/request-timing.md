# Request timing

The shared API instruments requests from both the browser gateway and the iOS client. It
uses a monotonic clock and a request-local context; no prompt, answer, token credential,
account identifier, or health measurement is copied into a timing report. Timing does not
change request budgets. External tracing is optional and exports the same fields (see
[Cloud Trace export](#cloud-trace-export)).

## Contract and interpretation

Normal API HTTP responses, including handled authentication/validation errors, have a generated `X-Request-ID` and a `Server-Timing: api;dur=...`
header (milliseconds, measured until response headers are sent). Assistant JSON responses
also have nullable `timing`: `request_id`, `total_ms`, and ordered `spans`. JSON total ends
before serialization, so it can be slightly smaller than the header total. Older clients
can ignore the additive field; the new iOS client also accepts older servers without it.

Stages include authentication, conversation load/save, router/execution queue waits, router,
tool model turns, repair model turns, tool execution, verification, Writer, and Editor.
Repeated stages are separate calls. Tool execution includes validation, thread scheduling,
and database/tool work; it is not SQL-only timing. Remaining API time includes graph setup,
card construction, safety checks and response assembly. Cancelled/failed calls retain their
elapsed time with an outcome instead of disappearing from the report.

Model spans include input/output token counts when available. The native Ollama adapter
converts `total_duration`, `load_duration`, `prompt_eval_duration`, and `eval_duration` from
nanoseconds into milliseconds. Missing backend metrics stay null. These backend durations
are **inside** model-call latency, not additional time. Load time is backend-reported load
work; exact queueing and network attribution require separate server/network instrumentation.

The browser gateway forwards the API headers and appends `web_identity`, `web_upstream`,
and `web_total`. Identity is the synthetic-account check. Upstream includes API execution;
web total includes identity and upstream. Do not add overlapping totals. Browser Request
timing also shows client request/JSON decoding and answer DOM-update time; DOM update is
not a measurement of final paint. iOS shows client request/decoding and the same API stages.
Client minus API elapsed time is residual overhead, not a pure network measurement.

Handled HTTP errors keep timing headers; the Web UI can display returned error-request timing. The iOS
answer disclosure covers decoded assistant responses, including clarification and refusal;
transport failures still use the existing error presentation. A server deployment and an
updated iOS build are needed before an existing physical-phone installation can show the
new server breakdown. Local implementation does not update a cloud deployment automatically.

## Cloud Trace export

With `HEALTHOPS_TRACE_EXPORTER=gcp`, every API request becomes an OpenTelemetry server span
named after its route template (`POST /v1/assistant/ask`), and every timing stage becomes a
child span: journal intake, router, tool execution, the `conditional_agent` Deep Agents run
and the rest of the list above. The GKE renderer enables it for Vertex deployments, and the
API's Kubernetes identity holds Cloud Trace Agent. Spans leave through the private Google API
address that the network policy already allows for Vertex, so the policy gains no rule.

Spans carry only an allowlist of attributes: stage, outcome, model name, prompt and
completion tokens, HTTP method, route template and status. Exceptions are not recorded, so
error messages that might quote input never leave the Pod. `console` prints spans locally;
`none`, the default, exports nothing. `HEALTHOPS_TRACE_SAMPLE_RATIO` (default 1.0) samples
whole requests. [`healthops/tracing.py`](../src/api-service/healthops/tracing.py) holds the
allowlist; [`tests/test_tracing.py`](../src/api-service/tests/test_tracing.py) checks that a
synthetic marker in a question appears in no span name or attribute.

## Read the code

- [API timing recorder and middleware](../src/api-service/healthops/timing.py)
- [Shared ask endpoint](../src/api-service/healthops/main.py)
- [Router and conversation handling](../src/api-service/healthops/assistant/routed.py)
- [Execution, repair and Writer](../src/api-service/healthops/assistant/orchestrator.py)
- [Ollama telemetry parsing](../src/api-service/healthops/assistant/model.py)
- [Web gateway](../src/web-frontend/web/main.py) and [timing disclosure](../src/web-frontend/web/static/app.js)
- [iOS client](../src/frontend-app/HealthOpsUploader/Sources/HealthOpsCore/APIClient.swift) and [answer view](../src/frontend-app/HealthOpsUploader/App/Views/ChatView.swift)

## Local diagnostic observation

A sequential concurrency-one synthetic run on an Apple M4 Pro, 48 GiB system memory, local
Ollama 0.35.0, used `qwen3:8b` plus `healthops-writer-focused16-step32:q4_K_M`. The base model
used a 32,768-token context and the Writer 14,336. Other development/test processes were
running, so this is a diagnostic sample, not a controlled latency benchmark or phone/cloud
comparison. The same explicit-date resting-heart-rate question was sent once through the
Web gateway and once directly to the API. Both completed with Step 32 generated answers.

| Measurement | Web path | Direct API |
| --- | ---: | ---: |
| Client request | 66.596 s | 66.554 s |
| API processing | 66.571 s | 66.550 s |
| Router | 12.650 s | 11.840 s |
| Two tool-model turns combined | 21.710 s | 21.907 s |
| Repair model | 14.130 s | 14.693 s |
| Writer | 18.017 s | 18.048 s |

Web identity checking took 18.917 ms; Web total minus upstream was about 19.5 ms. Web total
minus API header duration was about 21.8 ms. Actual tool execution took about 9.9 ms combined.
For the five model calls, input/output token counts were respectively 2191/81, 3068/56,
4468/240, 4087/229 and 4332/50 on both paths. Web model-server subdurations summed to about
7.43 s load, 41.07 s prompt evaluation and 17.63 s generation. The measured bottleneck was
serial model work, not gateway forwarding. These two samples do not establish p95 latency
or how the prior cloud-backed phone session compares.

The separate 15-day clarification regression exposed two issues: the execution date legend
omitted an option supported by routing, and the model called `decline_request` after successful
empty queries. The legend now includes 15 days. For an already validated window, the scope
guard rejects an `unsupported_time_range` decline and asks for evidence-backed missing-data
findings. It preserves medical refusals and unconfirmed/out-of-bounds window handling. Empty
synthetic metrics are not replaced with different metrics or fabricated records.
