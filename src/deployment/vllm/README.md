# Shared vLLM inference for Web and iOS

This deployment recipe runs a pinned third-party inference image. It is not a new
application container or a cloud provisioning script. The API, deterministic tools,
synthetic demo database and client authentication remain in their existing services.

## Status and prerequisites

The shared adapter and client timing contracts are locally tested. A real L4 run validated
BF16 Qwen3-8B plus Step 32 LoRA and two synthetic question types. In the serial repeated-prompt
comparison, Ollama Q4_K_M was faster (8.535 s median versus 15.761 s). Those different
precisions do not isolate framework performance. See [the measured configuration and limits](../../../docs/evidence/serving-l4-comparison-20261126.md).
This does not establish broad model quality, concurrency capacity or framework-only speed.

Use a Linux NVIDIA host supported by vLLM 0.32.0, NVIDIA Container Toolkit, Docker Compose,
and enough VRAM for Qwen3-8B plus its KV cache. The current NVIDIA build requires compute
capability at least 7.5; the existing V100 (7.0) is not a supported target for this recipe.
The portable CPU Ollama demo remains the MS4 default. Do not pull the CUDA image onto the Mac for a
performance comparison. Capacity and context length must be measured on the chosen GPU.

## Start the base-model server

On an already authorized GPU host, set `VLLM_MODEL_REVISION` to a reviewed **full Hugging
Face commit SHA** for `Qwen/Qwen3-8B`. This pins weights and tokenizer/chat template together.
The example deliberately has no floating default revision.

```sh
# From the repository root on the GPU host, after setting VLLM_MODEL_REVISION:
docker compose -f src/deployment/vllm/compose.yml config --quiet
docker compose -f src/deployment/vllm/compose.yml up -d --wait
curl --fail http://127.0.0.1:8003/v1/models
```

The first start downloads public weights into a named Docker volume. The HTTP port binds
only to loopback. Access it from the development machine through an existing private
network or SSH tunnel; never expose this unauthenticated model port publicly. On macOS,
Docker's `host.docker.internal:8003` reaches the host tunnel. On Linux, separately check
container reachability; a host loopback tunnel is not automatically reachable through
Docker's bridge gateway.

## Connect the synthetic demo

Once the verified BF16 base and Step 32 LoRA server below is reachable:

```sh
make web-demo-vllm
# If the API container reaches a different private model address:
# WEB_DEMO_MODEL_BASE_URL=http://private-model-host:8003 make web-demo-vllm
```

Both router and Writer now use vLLM by default. Routing/tool calls select `Qwen/Qwen3-8B`;
Writer and narrative repair (the editor stage) select
`healthops-writer-focused16-step32-bf16` on the **same endpoint**. The default is
`http://host.docker.internal:8003`; a router endpoint override also changes the Writer
endpoint unless a separate `WEB_DEMO_WRITER_BASE_URL` is explicitly supplied.
The target never starts a VM or the GPU server itself.

Preflight checks both names through `/v1/models`, and requires the default Step 32 model
entry to identify the base as its LoRA parent. A missing adapter stops startup before
changing the demo containers. Model names/parent metadata are not weight integrity checks:
run `verify_artifacts.py` on the GPU host first. No Ollama Writer bundle is needed for
this target. The accepted reconciliation bundle is still required locally, because its
small PyTorch model runs in the API container, independently of vLLM.

Initialization and the real-model smoke then run against the isolated synthetic database.
The smoke requires both configured model names, a generated Writer response and evidence
cards. It rejects template/fallback answers. `make web-demo` retains the CPU Ollama entry;
`make web-demo-external` retains explicit developer configurations. The model publication
prerequisite for a fresh CPU entry remains separate.

## Use the same serving path from the real app

vLLM is selected in the shared FastAPI service, not in JavaScript or Swift. Both clients
call the existing authenticated `/v1/assistant/ask` contract and receive the same evidence
and timing fields. The iPhone never downloads or runs vLLM.

The optional [API client overlay](../../../compose.vllm-client.yml) configures the non-demo
`api` service with the same router and Step 32 names:

```sh
# Configuration-only inspection is safe without a GPU or database startup:
docker compose -f docker-compose.yml -f compose.vllm-client.yml config --quiet
# Later, on the intended app development environment, after reviewing its database target:
# VLLM_API_BASE_URL=http://private-model-host:8003 docker compose \
#   -f docker-compose.yml -f compose.vllm-client.yml up -d --build api
```

This opt-in overlay leaves the database and authentication configuration in place. It
must not be mistaken for the isolated synthetic demo. No personal-data environment was
restarted or migrated during the configuration work.
For host-run API processes, use `HEALTHOPS_ASSISTANT_MODEL_BACKEND=vllm`, the base URL/name,
`HEALTHOPS_ASSISTANT_WRITER_MODEL_NAME=healthops-writer-focused16-step32-bf16`,
`HEALTHOPS_ASSISTANT_THINKING=false` and `HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED=true`.
Unset Writer backend/URL inherit the router backend/URL. The Kubernetes renderer already
supports the same setup with `--backend vllm --model-name Qwen/Qwen3-8B`, the private
`--model-url`, and the Step 32 `--writer-model`; rendering is not deployment verification.

Only LLM stages move to this server. Deterministic tools, reconciliation and authentication
stay in the API. The current RAG embedder uses Ollama's embedding protocol: a vLLM chat
endpoint is **not** used as its implicit fallback. Set a separate
`HEALTHOPS_KNOWLEDGE_EMBEDDING_BASE_URL` when reference retrieval is required; that endpoint
must serve the existing embedding model/protocol. The Compose overlay accepts this as
`KNOWLEDGE_EMBEDDING_BASE_URL`. Without it, reference retrieval stays
unconfigured for vLLM, while personal-history tools remain available. Migrating embeddings
requires a separate compatibility and corpus check, not a change of the chat model name.

## Hardware and concurrency boundaries

vLLM also has CPU backends and an Apple Silicon hardware plugin; a cloud VM is not an
intrinsic requirement. This repository's pinned CUDA image and BF16 LoRA recipe target
Linux NVIDIA hardware. A suitable local NVIDIA machine would work too. We have not
validated the Mac plugin, CPU vLLM or their Step 32 compatibility.

The LoRA overlay retains the previously exercised defaults: context 8192, one active
sequence and GPU memory utilization 0.90. `VLLM_MAX_MODEL_LEN`, `VLLM_MAX_NUM_SEQS` and
`VLLM_GPU_MEMORY_UTILIZATION` expose these limits for the next authorized GPU test.
Start with the baseline, then test sequence limits 2 and 4 under concurrent synthetic
requests while measuring memory, errors, queue time and latency. These are planned
experiments, not verified capacity. No quantized-model comparison is required for this step.

API admission limits and vLLM scheduling are separate: the ordinary API currently admits
two assistant requests per process, while vLLM schedules model calls within its own limit.
Increasing Kubernetes API replicas does not add GPU capacity. Neither vLLM nor Kubernetes
alone proves better latency or sustainable throughput; an actual concurrent workload is
needed. Multiple replicas must retain the existing shared rate-limit and identity controls.

## Request timing

`VLLMChatModel` sends Qwen3's `chat_template_kwargs.enable_thinking` and uses the existing
OpenAI tool-call parser. The server enables automatic tools with the `hermes` parser and
per-request metrics. Keep statistics enabled; disabling log statistics removes these metrics.

| Response metric | Shared API field | Meaning |
| --- | --- | --- |
| `queue_time_ms` | `queue_ms` | Scheduler queue wait |
| `time_to_first_token_ms` | `time_to_first_token_ms` | Scheduled request to first output token |
| `generation_time_ms` | `generation_ms` | First to last output token |
| `mean_itl_ms` | `mean_itl_ms` | Mean output token interval; may be null |

All values are milliseconds. Missing or invalid fields remain absent. TTFT includes more
than pure prefill and is never copied into `prompt_eval_ms`. API monotonic clocks still
measure the full HTTP model call and other stages. Server subdurations are nested diagnostics,
not extra time to add to the API total. Both Web and iOS decode/display optional values.
Aggregate Prometheus histograms must not be assigned to individual concurrent requests.

Compare backends only after matching checkpoint, quantization, thinking, prompt/output
lengths and concurrency. Record cold/warm runs, sample count, per-stage times and p50/p95;
measure the Writer separately from routing. A successful dual-model smoke establishes functionality, not throughput.

## Validation and sources

Protocol tests: `tests/test_vllm.py` in the API service. Preflight tests:
`scripts/tests/test_vllm_demo.py`. Swift: `swift test --filter RequestTimingTests` in the
frontend-app package. These tests do not load model weights.

- [vLLM 0.32.0 per-request metrics](https://docs.vllm.ai/en/v0.32.0/features/per_request_metrics/)
- [Qwen3 serving and thinking controls](https://qwen.readthedocs.io/en/stable/deployment/vllm.html)
- [vLLM GPU installation requirements](https://docs.vllm.ai/en/stable/getting_started/installation/gpu/)

## Shared-base Step 32 acceptance run

`compose.lora.yml` overrides the base recipe with one BF16 Qwen3-8B instance and the
rank-16 Step 32 adapter. The two served names are `Qwen/Qwen3-8B` and
`healthops-writer-focused16-step32-bf16`. The adapter is registered at server startup;
it is not fetched from disk on every Writer request. Runtime LoRA adds computation
compared with merged weights. This configuration passed the L4 startup and narrow synthetic acceptance test recorded above.

Set `VLLM_BASE_DIR` and `VLLM_WRITER_DIR` to local directories on the GPU host. First run:

```sh
python3 src/deployment/vllm/verify_artifacts.py   --base "$VLLM_BASE_DIR" --adapter "$VLLM_WRITER_DIR"
export VLLM_MODEL_REVISION=b968826d9c46dd6066d109eabc6255188de91218
docker compose -f src/deployment/vllm/compose.yml   -f src/deployment/vllm/compose.lora.yml config --quiet
# Only on an authorized GPU host:
docker compose -f src/deployment/vllm/compose.yml   -f src/deployment/vllm/compose.lora.yml up -d --wait
```

The verifier hashes every base file against the pinned manifest and both adapter files
against the evaluated export. The overlay starts at 8,192 tokens and concurrency one;
these are acceptance settings, not a capacity claim. API requests must fit the configured
context; do not silently truncate evidence to make a benchmark pass.

Point both API model backends at `vllm`, use the two served names above, and keep the
synthetic API/database isolated. The serial benchmark refuses non-synthetic `/v1/me`
identities, checks exact model names, and rejects fallback/incomplete answers:

```sh
python3 scripts/benchmark_model_serving.py   --credentials src/api-service/.local/web-demo/credentials.json   --end-date 2026-11-24   --expected-model Qwen/Qwen3-8B   --expected-writer healthops-writer-focused16-step32-bf16   --label vllm-l4-bf16-lora   --output .local/serving-benchmark/vllm.json
```

Use the demo manifest's current end date. The default sends two warmup questions
and six measured questions, records token counts and model-server metrics through the
shared API timing report, and keeps results local. Its small-sample median/min/max are
diagnostic only. It records evidence-card hashes for cross-run inspection, not a complete
semantic correctness score. Model names are checked but artifact verification remains the
separate prerequisite above.

Run the same questions on the same GPU with Ollama and its actual served names. Record
whether both Ollama models remain resident, quantization, context, output lengths and cold
startup separately. Q4_K_M Ollama versus BF16 vLLM is a comparison of deployed configurations,
not an isolated measurement of serving-framework speed. A merged-versus-LoRA experiment
also requires matched precision and prompts; the end-to-end benchmark alone cannot isolate
adapter arithmetic overhead.

On 2026-11-26, the existing synthetic L4 VM could not start because of zone capacity.
A separately authorized temporary L4 completed the comparison. Both backends generated
complete Step 32 answers and matching evidence cards in all six measured requests.
The report records cold-start failures, model identities, precision/context differences
and why the result does not justify changing the default serving backend.

## Configuration increment verified on 2026-11-29

Both vLLM names are now defaults in the Web target, and the non-demo API has an opt-in
Compose overlay. Local protocol tests simulate router, Writer and editor HTTP calls and
check returned server timing. Make-export tests verify endpoint propagation; preflight
tests reject absent/misregistered adapters. These checks do not load GPU model weights.
The earlier L4 evidence applies to its recorded configuration only. These local checks
did not start a VM. A subsequent separately authorized GPU run passed the shared path
and concurrency 1/2/4; see [the measured results and limits](../../../docs/evidence/vllm-concurrency-20261129.md).

- [vLLM CPU and Apple Silicon options](https://docs.vllm.ai/en/latest/getting_started/installation/cpu/index.html)

## Bounded multi-user validation

`scripts/benchmark_model_concurrency.py` validates concurrency one, two and four against
an already running loopback synthetic API. Provision four distinct synthetic users in
that isolated database and keep each credential file under `.local/`. The script checks
`/v1/me` for synthetic mode and distinct identity before sending any inference request.
It performs one warmup per user, then releases each measured batch through a thread
barrier. Errors remain in the report and cause a nonzero exit after measurement.

```sh
python3 scripts/benchmark_model_concurrency.py \
  --api-url http://127.0.0.1:8001 \
  --credentials .local/benchmark/user-0.json .local/benchmark/user-1.json \
    .local/benchmark/user-2.json .local/benchmark/user-3.json \
  --question 'Show my steps over the past 7 days.' \
  --expected-model Qwen/Qwen3-8B \
  --expected-writer healthops-writer-focused16-step32-bf16 \
  --concurrency 1 2 4 --repeats 3 \
  --output .local/benchmark/concurrency.json
```

Set `HEALTHOPS_ASSISTANT_MAX_CONCURRENCY=4` only on the isolated test API and choose
`VLLM_MAX_NUM_SEQS=4` on the authorized GPU server if memory permits. These are separate
admission limits. A four-client test against an API capped at two measures that queue,
not unrestricted four-request model capacity. Preserve the normal application defaults.

Reports include accepted/failed counts, client latency, per-batch wall time, completed
answers per second and the API/model-server timing payload. Exact base/Writer names,
complete status, generated narrative and evidence cards are required for acceptance.
Server timing is retained when returned; it is not fabricated when absent. A client
barrier proves concurrent requests, not simultaneous GPU kernels. Repeated prompts may
benefit from prefix caching. This small test does not establish production capacity,
tail-latency guarantees or semantic correctness for all questions.

Run the load-generator checks without cloud access:

```sh
uv run --directory src/api-service pytest -q \
  ../../scripts/tests/test_model_concurrency.py \
  ../../scripts/tests/test_model_serving_benchmark.py
```

## Keep a manual-test tunnel alive

A local browser demo may stay healthy while its external model tunnel is gone. Check
both the gateway readiness endpoint and the model's loopback `/health` endpoint before
classifying a failed question as a routing or Writer failure.

For an existing, authorized GPU VM, run a dedicated foreground connection in a terminal
that remains open (set `VM`, `PROJECT` and `ZONE` to the intended test instance):

```sh
gcloud compute ssh "$VM" --project "$PROJECT" --zone "$ZONE" --tunnel-through-iap -- \
  -N -T -S none -o ControlMaster=no -o ExitOnForwardFailure=yes \
  -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
  -L 127.0.0.1:8003:127.0.0.1:8003
```

Do not attach this forwarding-only connection to a short-lived administrative SSH
control master with an idle `ControlPersist` timeout. Dedicated forwarding, SSH keepalives
and a session-bounded reconnect supervisor serve different purposes: keepalives detect a
broken connection, while a supervisor can restart it. Any supervisor must stop at the
approved cleanup deadline and must never create or restart the VM itself.
