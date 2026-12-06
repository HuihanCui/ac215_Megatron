# Gemini latency on the public demo, compared with the Qwen baseline: 2026-12-04

## Result

The same two synthetic questions that the [Qwen serving comparison](serving-l4-comparison-20261126.md)
used were sent to the public Gemini demo. The median client latency was **1.70 s** (eight
requests), against **8.54 s** for the Qwen3-8B configuration (six requests). Both runs used
synthetic demo users only.

| Configuration | Requests | Median client latency | Bootstrap 95% interval of the median | Minimum | Maximum |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3-8B Q4_K_M on Ollama, one L4, Step 32 Writer narrative on (2026-11-26) | 6 | 8.535 s | 8.244 to 8.819 s | 8.238 s | 8.827 s |
| Gemini 3.5 Flash-Lite on Vertex AI, public demo, narrative off (2026-12-04) | 8 | 1.704 s | 1.632 to 1.886 s | 1.518 s | 1.962 s |

Medians use linear interpolation between order statistics; the intervals resample the
requests 10,000 times with a fixed seed (`src/api-service/eval/stats.py`). With six and eight
requests, these intervals describe the variation of this small sample, not of all questions.

## Where the time went (Gemini, server-side spans, medians of eight requests)

| Stage | Median |
| --- | ---: |
| Journal intent call (`journal_intake`, Gemini) | 0.708 s |
| Router call (`router`, Gemini) | 0.869 s |
| Deterministic tool execution | 0.014 s |
| Server total | 1.626 s |

The fast path makes two model calls and no tool-loop call: the router produces a structured
request and deterministic tools answer it. The journal intent call alone took a median 43% of
the server time, which makes merging it into the router call the next latency candidate.
Each request used about 5,086 prompt tokens and 112 completion tokens across both calls.

## Questions and configuration

1. How did my resting heart rate change from 2026-11-18 to 2026-11-24?
2. Show my steps from 2026-11-18 to 2026-11-24.

- Gemini run: four iterations of both questions against the public classroom demo; model
  `google/gemini-3.5-flash-lite`, prompt version `2026-11-29.2`, temperature 0, 800 output
  tokens; all eight answers `answered` / `complete` with two evidence cards.
- Qwen run: see the [serving comparison](serving-l4-comparison-20261126.md) for hardware,
  context sizes and the warmup procedure.
- Raw responses stay in ignored local directories; this page copies aggregate values only.

## Limits

- Two questions, both on the fast path. The 133-case live run of 2026-12-05, which includes
  journal writes, conditional analysis and reconciliation, measured p50 2.15 s and p95 4.46 s
  per request on a local API ([record](live-eval-20261205.md)).
- The configurations differ in more than the model: the Qwen run generated a Writer narrative,
  ran on one GPU behind an IAP tunnel and used the full tool loop of that revision, while the
  Gemini run used the routed fast path with narrative off. The comparison is between the two
  deployed workflows, not between the two models at equal settings.
- Prompt version `2026-11-29.2` predates the 2026-12-05 router change that removed
  evaluation-specific shortcuts; this measurement does not describe the current revision.

## Why there is no equal-settings rerun of Qwen

An equal-settings comparison would serve Qwen3-8B again on a GPU VM and send it the current
evaluation banks. The Qwen-era workflow does not implement the journal intake, multilingual
journal journeys or workout-date lookups that most of those cases test, so it could not answer
them, and the comparison would measure missing features rather than serving speed. This page
therefore records an end-to-end migration result on a fixed two-question probe. Latency of the
current workflow is reported on its own, as p50 and p95 over a full run of the banks
([method](../evaluation.md)).
