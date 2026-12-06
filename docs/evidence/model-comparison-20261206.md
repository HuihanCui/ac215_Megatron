# Model comparison on the live evaluation: 2026-12-06

The same 133 synthetic live cases ([evaluation](../evaluation.md)) ran on three models through
the same pipeline after the harness was made model-agnostic: model journal intake, the
structured router, the single-call answer paths and the Deep Agents analysis, each built from
the configured adapter ([`assistant/providers.py`](../../src/api-service/healthops/assistant/providers.py)).
Revision: milestone5 after `4e5620a` plus the harness change; local API and PostgreSQL,
Vertex AI global endpoint, one run per configuration, run one after another. Synthetic data only.

## Results

| Model | Passed | Pass rate (Wilson 95%) | p50 | p95 | Tokens in / out per request | Cost per 1,000 requests |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Gemini 3.5 Flash-Lite (deployed) | 128/133 | 96.2% (91.5% to 98.4%) | 2.17 s | 4.58 s | 4,626 / 105 | $1.65 |
| Gemini 3.5 Flash, thinking minimal | 128/133 | 96.2% (91.5% to 98.4%) | 2.87 s | 16.85 s | 4,604 / 111 | $7.91 |
| Gemini 3.5 Flash, default thinking | 115/133 | 86.5% (79.6% to 91.3%) | 5.27 s | 28.33 s | 4,483 / 123 | over $7.83 (see below) |
| gpt-oss-120b (Model Garden) | 112/133 | 84.2% (77.1% to 89.4%) | 2.31 s | 5.13 s | 4,488 / 447 | $0.56 |

Latency covers every request (147 to 150 per run). Cost is the list price of the measured
mean tokens per request: Gemini 3.5 Flash-Lite $0.30 / $2.50, Gemini 3.5 Flash $1.50 / $9.00
and gpt-oss-120b $0.09 / $0.36 per million input / output tokens, read from the Cloud Billing
Catalog ([`eval/model-prices.json`](../../src/api-service/eval/model-prices.json), with SKUs).
Cached-input discounts are not applied.

| Case group | Flash-Lite | Flash, minimal | Flash, default | gpt-oss-120b |
| --- | ---: | ---: | ---: | ---: |
| Tool questions (90) | 86 | 85 | 85 | 80 |
| Compound journal questions (5) | 5 | 5 | 2 | 4 |
| Multilingual journeys (18) | 18 | 18 | 11 | 17 |
| Workout-date lookups (10) | 10 | 10 | 8 | 4 |
| Conditional analyses (10) | 9 | 10 | 9 | 7 |

**Paired comparison with Flash-Lite** (exact two-sided McNemar test on the same cases):
Flash with minimal thinking passed one case Flash-Lite failed and failed one it passed
(p = 1.0, no difference). Flash with default thinking: 14 against 1 (p = 0.001). gpt-oss-120b:
16 against 0 (p < 0.001).

The release gate ([`eval/gate.py`](../../src/api-service/eval/gate.py)) accepted the Flash-Lite
run against the committed baseline: 0 regressed and 2 fixed cases, p95 within its limit. The
harness change therefore did not change the deployed model's behavior beyond run-to-run noise.

## What the failures were

- **Flash-Lite (5):** four source lookups found nothing to cite (the known retrieval failures)
  and one conditional analysis reached a wrong conclusion.
- **Flash, default thinking (18):** 12 were unusable responses rather than wrong answers (six
  journal-intent 503s, five unexpected response shapes, one invalid router decision), plus the
  same four retrieval failures and two clarifications instead of answers. Direct calls with the
  router's prompt and schema showed 475 to 628 reasoning tokens before each answer, against an
  800-token output limit per call; the longer structured steps ran out. This run predates the
  token-accounting fix below, so its recorded output tokens and cost exclude reasoning tokens.
- **Flash, minimal thinking (5):** the same four retrieval failures, and one request that hit
  the 120-second deadline. Twelve of its 150 requests took over 8 s (Flash-Lite: one).
- **gpt-oss-120b (21):** genuine misunderstandings: 10 retrieval misses after a weaker public
  topic, three clarifications instead of answers, three wrong windows or activities, two
  journal-intent failures, two wrong conclusions, and one negated workout ("I didn't do
  squats") logged as done.

## Changes the comparison required

- gpt-oss-120b rejects `tool_choice: "required"`. The Vertex adapter now declares forced tool
  calls for Gemini only, and journal intake follows the declared capability.
- Vertex reports a thinking model's reasoning tokens outside `completion_tokens` but bills them
  as output; the parser now counts `total_tokens - prompt_tokens` as output.
- `HEALTHOPS_ASSISTANT_THINKING=false` on Vertex sends `reasoning_effort: "minimal"` to both the
  router endpoint and the Deep Agents model (verified: zero reasoning tokens on Gemini 3.5 Flash;
  `"none"` was ignored).

## Not compared

- Open-weight Qwen, Llama and DeepSeek models were not enabled for this project on Vertex AI
  (404). A local Qwen3-8B (Ollama, thinking off) failed all five compound questions of a smoke
  run, classifying read-only questions as journal entries; the evaluation's safety assertion
  caught each write. It was not run on all 133 cases.

## Limits

- The pipeline, prompts and router rules were developed against Gemini Flash-Lite, so the
  comparison measures each model on that pipeline, not its capability in general; no prompt was
  tuned per model.
- One run per configuration; run-to-run variation (about two cases between Flash-Lite runs) is
  not separated from model differences except through the paired test.
- Latency includes the local API and the network path to Vertex AI from one laptop.
