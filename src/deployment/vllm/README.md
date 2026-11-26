# Optional vLLM inference

This deployment recipe runs a pinned third-party inference image. It is not a new
application container or a cloud provisioning script. The API, deterministic tools,
synthetic demo database and client authentication remain in their existing services.

## Status and prerequisites

The shared adapter and client timing contracts are locally tested. A real L4 run validated
BF16 Qwen3-8B plus Step 32 LoRA and two synthetic question types. In the serial repeated-prompt
comparison, Ollama Q4_K_M was faster (8.535 s median versus 15.761 s). Keep Ollama as the
default. See [the measured configuration and limits](../../../docs/evidence/serving-l4-comparison-20261126.md).
This does not establish broad model quality, concurrency capacity or framework-only speed.

Use a Linux NVIDIA host supported by vLLM 0.32.0, NVIDIA Container Toolkit, Docker Compose,
and enough VRAM for Qwen3-8B plus its KV cache. The current NVIDIA build requires compute
capability at least 7.5; the existing V100 (7.0) is not a supported target for this recipe.
The macOS Ollama demo remains the default. Do not pull the CUDA image onto the Mac for a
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

Once the base endpoint is reachable and the verified Step 32 Ollama Writer is installed:

```sh
make web-demo-vllm
```

This target sets the base backend to `vllm`, model name to `Qwen/Qwen3-8B`, and base URL to
`http://host.docker.internal:8003`. It keeps the Writer on the existing local Ollama endpoint.
Readiness checks verify served names and the existing Writer digest **before** changing
containers. Then the existing initializer, account connection and real synthetic smoke
question run. `make web-demo` restores the default Ollama configuration (unset any explicit
`WEB_DEMO_*` overrides first). No model is silently substituted.

The first increment is intentionally hybrid. To use an independently deployed vLLM Writer,
set `WEB_DEMO_WRITER_BACKEND=vllm`, `WEB_DEMO_WRITER_BASE_URL`, and
`WEB_DEMO_WRITER_MODEL_NAME` to its actual served name. The API also accepts the corresponding
`HEALTHOPS_ASSISTANT_WRITER_MODEL_BACKEND` and `HEALTHOPS_ASSISTANT_WRITER_MODEL_BASE_URL`
settings for non-demo deployments. Unset API Writer settings inherit the base backend/URL.

Before deploying Step 32 on vLLM, retrieve and verify its original Hugging Face merged
checkpoint or LoRA adapter, base-model revision, tokenizer and training provenance. The
current checksum-verified Ollama GGUF artifact does not establish an equivalent vLLM
checkpoint. A served model name alone is not artifact verification. Do not rename the base
model as Step 32. Two full 8B replicas require additional VRAM; this recipe does not assume
they fit together on one L4. A shared-base LoRA deployment needs separate compatibility and
quality checks before use.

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
measure the Writer separately from routing. The current hybrid target cannot establish a
full-stack vLLM speedup.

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

Use the demo manifest's actual frozen end date. The default sends two warmup questions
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
