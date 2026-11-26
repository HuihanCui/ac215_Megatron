# Same-L4 serving comparison — 2026-11-26

## Result and decision

Both configurations completed two warmup and six measured synthetic API questions, with
complete answers, generated Step 32 narratives and evidence cards. Ollama Q4_K_M was faster
for this serial workload. Keep Ollama as the default; retain vLLM as a verified optional
backend. This experiment does not support a blanket vLLM latency improvement claim.

| Configuration | Measured requests | Median client latency | Minimum | Maximum |
| --- | ---: | ---: | ---: | ---: |
| vLLM 0.32.0, BF16 base + Step 32 LoRA | 6 | 15.761 s | 14.511 s | 16.980 s |
| Ollama 0.35.1, Q4_K_M base + merged Step 32 GGUF | 6 | 8.535 s | 8.238 s | 8.827 s |

The vLLM median was 1.847 times the Ollama median. This is a comparison of these deployed
configurations, not a controlled comparison of frameworks at matched precision.

## Environment and reproducibility

- One temporary GCP `g2-standard-4`: NVIDIA L4, 23,034 MiB reported VRAM, 4 vCPU, 16 GiB RAM.
  Driver 580.178.04; 100 GB pd-balanced disk. Servers ran sequentially on the same GPU.
- The FastAPI benchmark container and PostgreSQL synthetic database ran locally on macOS.
  Both servers were reached through the same IAP/SSH path. The regular Web demo was unchanged.
- Concurrency one; temperature zero; thinking disabled; 800 output-token ceiling.
  API deadline 120 s and Writer timeout 30 s were unchanged.
- vLLM context 8,192, max sequences one, GPU utilization setting 0.90; automatic prefix
  caching and compiled execution. Model loading reported 15.36 GiB; observed GPU allocation
  during inference was 19,527 MiB. This does not establish a concurrent capacity limit.
- Ollama kept both models resident, all 37 layers offloaded to CUDA. Base context 8,192;
  the existing Writer Modelfile overrides the server default with context 14,336.
  Residency reported approximately 6.30 GB and 7.02 GB respectively, entirely in VRAM.
- `scripts/benchmark_model_serving.py` validates synthetic identity and exact served names,
  sends two warmup questions then three repetitions of each question, and rejects incomplete,
  fallback or missing-card responses. Raw evidence stays in ignored `.local/serving-benchmark/`.

Questions use the demo's frozen date range:

1. How did my resting heart rate change from 2026-11-18 to 2026-11-24?
2. Show my steps from 2026-11-18 to 2026-11-24.

The script's README command is in [the serving guide](../../src/deployment/vllm/README.md).
These are repeated cache-friendly prompts, not six independent use cases or a p95 study.
The router/tool templates differ between native Ollama and OpenAI-compatible transport;
input token counts therefore differ. Writer prompt counts match, while the steps Writer
output length differs. No matched-precision, merged-versus-LoRA or concurrency experiment
was performed.

## Stage measurements

Numbers below are arithmetic means over the three measured repetitions of each question.
Model HTTP latency includes network and response overhead; server subdurations are nested
and must not be added to it. Each answer used one router, two tool-model calls and one Writer.

| Question / backend | Router HTTP | Tool-model HTTP, per call | Writer HTTP | Writer input/output tokens |
| --- | ---: | ---: | ---: | ---: |
| Heart rate / vLLM | 5.083 s | 3.001 s | 3.393 s | 4,332 / 50 |
| Heart rate / Ollama | 2.638 s | 1.768 s | 2.026 s | 4,332 / 50 |
| Steps / vLLM | 4.841 s | 2.878 s | 6.311 s | 4,085 / 95 |
| Steps / Ollama | 2.572 s | 1.678 s | 2.819 s | 4,085 / 83 |

vLLM Writer TTFT was approximately 85 ms for both questions; generation was 3.184 s and
6.096 s, with mean token intervals around 65 ms. Ollama Writer prompt evaluation was
24–26 ms on the repeated prompts; generation was 1.162 s and 1.934 s. Measured Ollama
Writer load duration was only 1.6 ms, so the steady-state comparison did not repeatedly
load the Writer from disk. vLLM scheduler queue times were around 0.02 ms.

| Question / backend | Router input/output tokens | Tool call 1 + 2 input tokens (mean per call) | Tool output tokens (mean per call) |
| --- | ---: | ---: | ---: |
| Heart rate / vLLM | 2,375 / 81 | 4,350.5 | 46 |
| Heart rate / Ollama | 2,191 / 81 | 3,805 | 46 |
| Steps / vLLM | 2,371 / 77 | 4,209 | 44 |
| Steps / Ollama | 2,187 / 77 | 3,663.5 | 44 |

The API obtained vLLM metrics from each inference response, not from aggregate Prometheus
counters. TTFT is not pure prefill. Monotonic clocks separately measured the complete API
and model HTTP calls. The dominant difference in this workload was decoding, consistent
with the measured generation durations; the experiment does not isolate the contribution
of quantization, kernels or adapter arithmetic.

## Output and artifact checks

All measured evidence-card hashes matched across backends for each question. The manually
inspected heart-rate smoke answers both reported a 1 bpm endpoint increase, matching both
synthetic source cards. This is a narrow correctness check, not a full quality evaluation.

Pinned artifacts:

- HF base `Qwen/Qwen3-8B` revision `b968826d9c46dd6066d109eabc6255188de91218`.
- Base manifest SHA-256 `6802f6887d0f75414e4b77c433499ed098a21b9bf747d6a2583510a717c949da`;
  every listed file was verified.
- Rank-16 Step 32 adapter SHA-256 `d6dcac6796efaf80212083bcb052fdc60d5b0b6a26137b32e9fa2816afd9c2c2`;
  config SHA-256 `94790a597698e51a388413d0b1e15251009ac12c50fcfd2881b067ba0d58b506`.
- Ollama base manifest `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`.
- Ollama Writer manifest `bc05fa43cc211a45dc0e6385f920abde7a2410c0865e35f3dcf8b0725d7d9251`;
  GGUF SHA-256 `c756f03137ac9cf77e16f9f2da9fe822385c2bebc579f8aa974b20cd597f5b11`.
- vLLM image digest `sha256:befccf0e7e4089aa23926bb6f887a85c0d46c2a99e6de5c5ffdf5cb7957c5b34`.
- Ollama image digest `sha256:292ee7945dfc3d5840a181f3ab86fedb1e66703e02c8af98b50f4da56b7e278c`.

## Startup failures and operational limits

The existing synthetic L4 VM twice failed to start because of zone capacity. The separately
approved temporary VM started successfully with a 7,200 s automatic STOP policy. vLLM's old
`--disable-log-requests` flag was rejected by 0.32.0; the recipe now uses
`--no-enable-log-requests`. Its weight load took 108 s and compilation about 70 s, excluded
from warm request latency.

Ollama's first cold API request exceeded the unchanged 120 s deadline. Separate model
preloading succeeded. A subsequent Writer call reloaded at its Modelfile context length;
that 18.49 s load is recorded in the smoke response and excluded from measured samples.
An interrupted SSH tunnel also caused one fast connection failure; it was restored before
measurement. These failures remain in local evidence rather than being hidden as samples.

The cloud experiment used no personal data or production configuration. Cleanup is recorded
separately in the project progress log after confirming deletion through the Compute API.
