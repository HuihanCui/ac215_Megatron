# Assistant evaluation

This page states what the live assistant evaluation contains, how a case passes, how results
are summarized and which results are on record. Every case uses synthetic users and data.

## What is evaluated

The live evaluation for the Gemini workflow has 133 cases in five banks under
[`src/api-service/eval/`](../src/api-service/eval). Each case runs on its own synthetic
account through the authenticated API.

| Bank | Cases | A case passes when |
| --- | ---: | --- |
| `journal_tool_questions.synthetic.jsonl` | 90 | Its required operation (ten cases each for daily summary, period comparison, availability, device reconciliation, project reference, paired records, public definition, public guidance and journal query) succeeded on usable data, and the turn wrote nothing |
| `journal_multitool.synthetic.jsonl` | 5 | Both required operations succeeded, the literal expected values appear in the answer, and stated absences (no steps, no meal) hold in the evidence. Its `reject` notes are for a human reviewer and are not scored |
| `assistant_multilingual_journeys.synthetic.jsonl` | 18 | Every turn of a multi-turn journal journey (25 turns, five languages) saved, corrected, undid or read exactly the expected entries, compared with the database; read-only turns wrote nothing |
| `workout_metric.synthetic.jsonl` | 10 | After a logged workout, the wearable reading on the right day (training dates, day offset, value and baseline) was reported |
| `conditional_analysis.synthetic.jsonl` | 10 | The Deep Agents analysis completed: the trigger was recognized and checked first, an association was computed for each named follow-up metric only when a source met the trigger, and only for those sources |

The conditional bank, added on 2026-12-05, is the only bank that reaches the Deep Agents
path; the other 123 cases are answered by deterministic tools after routing, or by the journal
intake. Older banks in the same folder (development, held-out, routed, reconciliation,
reference and writer sets) belong to earlier model configurations; their results are in
[`src/api-service/eval/RESULTS.md`](../src/api-service/eval/RESULTS.md) and the
[evidence index](evidence/README.md).

Scoring rules are code, next to each bank's live test:
[`test_journal_banks_live.py`](../src/api-service/tests/test_journal_banks_live.py),
[`test_multilingual_journeys.py`](../src/api-service/tests/test_multilingual_journeys.py),
[`test_workout_metric_journeys.py`](../src/api-service/tests/test_workout_metric_journeys.py)
and [`test_conditional_analysis.py`](../src/api-service/tests/test_conditional_analysis.py).
Fixtures are checked without a model in CI: a scripted run must load each history and score as
the live run would, and a scripted agent that follows the tool contract passes all ten
conditional cases.

## Running it

From `src/api-service/`:

```bash
uv run python scripts/eval_live.py --check
uv run python scripts/eval_live.py
```

`--check` lists missing settings and calls nothing. A run needs the dedicated test database
(`HEALTHOPS_TEST_DATABASE_URL`, database `healthops_test`), the model under evaluation (by
default Vertex Gemini 3.5 Flash-Lite, which needs `HEALTHOPS_EVAL_VERTEX_PROJECT` with
Application Default Credentials; see [Comparing models](#comparing-models)), the Ollama embedder for project-reference cases
(`HEALTHOPS_KNOWLEDGE_EMBEDDING_BASE_URL`; the runner ingests the project documents into the
test database) and the reconciliation model for reconciliation cases
(`HEALTHOPS_RECONCILE_MODEL_DIR`). Without the last two the runner stops unless
`--allow-missing` is given, which excludes those cases and records the exclusion. Public
definition and guidance cases fetch public sources over the network.

The runner writes one JSON line per case, `summary.json`, `summary.md` and `stages.json` to
`src/api-service/.local/eval/live-<timestamp>/`, which Git ignores. The summary names the
revision, model, prompt version and router version.

The release workflow retains only aggregate stage statistics, summaries and the gate decision.
Local `stage_timings` entries align with the request order in `latency_s`. Use them to distinguish
an intake delay from a stalled analysis. The `conditional_agent` span contains the model turns
(`conditional_model`) and tool calls. Likewise `vertex_auth` is part of the surrounding model
call. Do not add nested spans to request time. A timed-out parent can cancel its inner turn.
The parent reports the timeout, and the interrupted turn reports cancellation. Latency alone
cannot distinguish network delay from provider queueing or computation.

## Repeated trials

Run five full trials from the same clean checkout and model configuration. Use synthetic
test data and a fresh output directory. Each trial uses the live model and incurs its cost.
Start in `src/api-service/` with the settings described above. Enable the optional writer
to observe explanation failures alongside task outcomes.

```bash
export HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED=true
mkdir -p .local/eval
out="$(mktemp -d .local/eval/repeat-XXXXXXXX)"
for i in 1 2 3 4 5; do
  uv run python scripts/eval_live.py --out "$out/run-$i" || break
done
uv run python scripts/pass_at_k.py "$out"/run-* > "$out/reliability.json"
```

The [aggregator](../src/api-service/scripts/pass_at_k.py) joins verdicts by case ID.
It rejects missing or duplicate cases, filtered runs, repeated timestamps, dirty revisions
and mismatched recorded configurations. Keep the same data, external services and credentials
throughout. For exactly five trials per case, **pass@5** is the fraction of the 133 cases
that passed at least once. **pass^5** is the fraction that passed all five times. A case that
passes four times contributes to pass@5 and to the mixed count. A multi-turn journey has
one verdict per trial. The mean pass rate across 665 verdicts is a separate statistic.

For each successful HTTP response the local case row records `writer_outcomes` separately.
A draft issue (`narrative_check_reason`) can be repaired. Count final fallbacks using
`narrative_status` and `narrative_reason`. Neither metric grades identical wording or the
browser presentation. The single-run release gate and its thresholds stay unchanged.

## How results are summarized

Each case row holds pass or fail, the latency of every request it sent and its token counts.
[`src/api-service/eval/stats.py`](../src/api-service/eval/stats.py) turns the rows into:

- **Pass rate with a Wilson 95% interval.** A perfect 133/133 is compatible with a true pass
  rate as low as 97.2%, so the interval is reported next to the count.
- **Latency p50 and p95 over requests.** Half of the requests finished within p50 and 95%
  within p95. Multi-turn cases contribute one latency per turn, so the run has more latency
  samples than cases. p95 rests on the slowest few percent of requests.
- **Bootstrap 95% intervals for p50 and p95.** Requests are resampled with replacement
  10,000 times and the statistic recomputed; the middle 95% of those values is the interval.

Latency is measured around each call to the in-process API, so it includes every model call
and database query but no network between a client and the API.

All of this comes from a single run: the latencies are recorded while the cases are scored,
so percentiles and intervals add no model calls. Repeating the whole run measures a different
thing, the variation between runs caused by model nondeterminism and network conditions, and
multiplies the model cost by the number of repetitions. A release check needs one run; a
published comparison between configurations is stronger with three.

Token counts cover the journal intake, router and tool-loop calls, and the Deep Agents turns
(recorded on the `conditional_agent` timing span). A run's cost is the token totals multiplied
by the Vertex AI price list for the model used. On the fast path one request used about 5,100
prompt tokens and 110 completion tokens in December 2026
([record](evidence/gemini-public-latency-20261204.md)).

## Results on record

| Date | Revision | Cases | Result | Latency | Raw outputs |
| --- | --- | ---: | --- | --- | --- |
| 2026-12-02 | [`95704ee`](https://github.com/HuihanCui/ac215_Megatron/commit/95704ee47c46ec4eed1b366d3ad382e3d34ba3eb) | 113 (90 + 5 + 18) | 113 met their scoring criteria | not recorded | not retained in the repository |
| 2026-12-04 | public demo, prompt `2026-11-29.2` | 2 questions × 4 | latency probe only | median 1.70 s ([record](evidence/gemini-public-latency-20261204.md)) | ignored local directory |
| 2026-12-05 | `5beb429` and the journal-day fallback, prompt `2026-12-05.2` | 133 (all five banks) | 126/133 (94.7%; Wilson 95% 89.5% to 97.4%) | p50 2.15 s, p95 4.46 s over 150 requests ([record](evidence/live-eval-20261205.md)) | ignored local directory |
| 2026-12-06 | `4e5620a` and the model-agnostic harness, prompt `2026-12-05.2` | 133 (all five banks), four model configurations | Gemini 3.5 Flash-Lite 128/133 (96.2%; Wilson 95% 91.5% to 98.4%); gate accepted it against the baseline | Flash-Lite p50 2.17 s, p95 4.58 s over 150 requests ([record](evidence/model-comparison-20261206.md)) | ignored local directory |

The 2026-12-02 run predates the workout-date and conditional banks, and its scoring script
is not in the repository; the scoring rules above were written on 2026-12-05. All seven
failures of the 2026-12-05 run are source lookups that found nothing to cite; the record lists
the cause of each and a fix made during the run after a smoke failure.

## Comparing models

The live cases do not depend on one model. `HEALTHOPS_EVAL_MODEL_BACKEND` (`vertex`, `ollama`,
`vllm` or `openai_compatible`), `HEALTHOPS_EVAL_MODEL_NAME`, and either
`HEALTHOPS_EVAL_VERTEX_PROJECT` or `HEALTHOPS_EVAL_MODEL_BASE_URL` select the model;
`HEALTHOPS_EVAL_MODEL_THINKING=false` turns reasoning off where the backend supports it. Every
model runs the same model-led pipeline (`HEALTHOPS_ASSISTANT_STRUCTURED_ROUTING=true`): journal
intake, the structured router, the single-call answer paths and the Deep Agents analysis, each
built from the configured adapter.

```bash
HEALTHOPS_EVAL_MODEL_BACKEND=ollama HEALTHOPS_EVAL_MODEL_NAME=qwen3:8b \
HEALTHOPS_EVAL_MODEL_BASE_URL=http://127.0.0.1:11434 HEALTHOPS_EVAL_MODEL_THINKING=false \
  uv run python scripts/eval_live.py --out .local/eval/qwen3-8b
uv run python scripts/compare_models.py .local/eval/flash-lite .local/eval/qwen3-8b
```

[`scripts/compare_models.py`](../src/api-service/scripts/compare_models.py) refuses runs over
different case sets and reports pass rate with its Wilson interval, request latency p50 and
p95, tokens per request and the list-price cost of 1,000 requests from
[`eval/model-prices.json`](../src/api-service/eval/model-prices.json) (read from the Cloud
Billing Catalog, with SKU identifiers). Results: [model comparison](evidence/model-comparison-20261206.md).

## Release gate

Continuous delivery runs the same five banks on the exact commit that passed CI, in parallel
with the image build, and deploys only if
[`eval/gate.py`](../src/api-service/eval/gate.py) accepts the run. The rules live in
[`eval/gate-policy.json`](../src/api-service/eval/gate-policy.json) and compare the run with
the committed [baseline](../src/api-service/eval/baselines/live-20261205.json), which stores
only each case's group and outcome from the 2026-12-05 run:

| Rule | Blocks the release when |
| --- | --- |
| Coverage | any baseline case did not run |
| Floor | the pass rate is below 90%, about the lower end of the baseline's Wilson interval |
| Paired regressions | regressions (baseline pass, now fail) outnumber fixes beyond chance: one-sided exact McNemar test, p < 0.05 |
| Zero tolerance | any multilingual journey regresses; those cases write journal entries |
| Latency | request p95 exceeds 1.5 times the baseline p95 (4.46 s) |

The paired test uses the fact that the same cases run every time. Only cases whose outcome
changed carry information: with five regressions and no fixes, p = 1/32 and the release stops;
two regressions and two fixes (p = 0.69) look like the run-to-run variation already observed on
public lookups. A deliberately improved release can replace the baseline with
`eval/gate.py RUN/cases.jsonl --write-baseline PATH` in a reviewed commit.

The gate job uses its own service account, which may only call Vertex AI and can be assumed
only by this repository's CD workflow on `main`. It uploads `summary.json`, `summary.md` and
the gate decision, not answers or failure text. Its reconciliation model is the
checksum-pinned release artifact; the baseline run used a local copy of the bundled model, which
does not affect the reconciliation cases' pass rule (the tool ran and answered).

## Keeping evaluation questions out of the code

A question copied into a router example or a regular expression is answered from memory, so
its score says nothing about new questions. On 2026-12-05 the router lost three such
shortcuts: an exact-match rule for one reference question, a table of suggested questions
that skipped the model (two of them matched evaluation cases), and six prompt examples that
repeated evaluation questions word for word. Undo and correction requests, which only fixed
command phrases could trigger, are now classified by the journal intake model in any wording.

[`tests/test_eval_contamination.py`](../src/api-service/tests/test_eval_contamination.py)
fails when any seven-word phrase (eight characters for Chinese) of an evaluation question
appears in the application code, including text written with `\uXXXX` escapes. One listed
exception remains: the offline backend, which has no model, still accepts fixed correction
commands, and one journey turn begins with one of them. The live evaluation runs the Vertex
path, which never consults those commands.

## Next run

The remaining failures point at retrieval rather than routing: scope rules that exclude the
right project document, vector-only recall, a Wikipedia relevance check that misses acronyms,
and router topics that exceed the public-lookup limit. The same four lookups failed for every
Gemini configuration on 2026-12-06. After fixing them, run `scripts/eval_live.py` again and add
a row; three runs would also measure run-to-run variation.
