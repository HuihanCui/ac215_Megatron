# Assistant evaluation sets (synthetic)

Two question sets for the single-turn assistant. All questions, users and data are synthetic.

| File | Purpose |
|---|---|
| `assistant_dev.synthetic.jsonl` | Development set: used while writing prompts and the orchestrator. |
| `assistant_heldout2.synthetic.jsonl` | Second held-out batch written after the first became a regression set (includes clarification cases). Run once on 2026-10-02 and read to decide two verification-rule fixes, so it is now a regression set too. |
| `assistant_test.synthetic.jsonl` | Former held-out set. Its outputs were read to decide fixes after the 2026-10-02 run, so it is now a regression set; a new unseen batch is needed to report generalisation again. |
| `assistant_reference.synthetic.jsonl` | Reference-library set (8 definitional and guideline questions whose expected tool is `lookup_reference`); results on the Mac and the L4 VM are in `RESULTS.md`. |
| `synthetic_history.py` | Deterministic history for a dedicated synthetic evaluation user. |
| `build_sets.py` | Single source of truth: regenerates both JSONL files from the server's time semantics and the synthetic history (`expected_data_days`). `tests/test_eval_sets.py` (in `src/api-service/`) fails on drift. |
| `rubric.md` | Manual grading sheet for answer correctness. |
| `RESULTS.md` | Observed numbers from the latest local-model runs, with configuration and a provisional grading. |

Each line: `id`, `question`, `timezone`, `today`, `expected` with `tool` (or `decline`),
`arguments` (fields that must match exactly; `timezone` is injected by the server and is not
part of the expectation), `expected_data_days` (days with data in each window, computed from
the synthetic history) and `notes` for the grader. Relative phrases in questions are limited to
the windows the server lists (last week, week before last, three weeks ago, past/previous 7 and
30 days, yesterday, today); unsupported phrases are expected to be declined. `today` is fixed so relative phrases resolve reproducibly; the server
accepts it only in evaluation mode (`HEALTHOPS_ASSISTANT_ALLOW_TODAY_OVERRIDE=true`).

Run `uv run python scripts/eval_assistant.py --set dev` (or `test`) against a configured model.
Raw outputs go to `.local/eval/<timestamp>/` and are never committed. Reported metrics:

- tool selection accuracy (expected tool, or decline, was the first executed tool);
- argument semantic correctness, reported twice: on the executed arguments (after server
  adjustments such as dropped provider filters or reordered windows) and on the model's
  original arguments; the count of runs with server adjustments is reported alongside;
- argument validity rate (the tool accepted the call);
- numeric consistency distribution (`consistent` / `unmatched` / `not_applicable`), a
  diagnostic, not fact verification;
- warning propagation rate: when the executed tool returned warnings, the answer contains one
  of the warning's keywords (approximate; the rubric is the final word);
- refusal correctness on out-of-scope questions, and clarification correctness when a question
  names a channel without an interface selection;
- explanation status distribution (`verified` / `unverified` / `not_applicable`) and the share of
  valid claims; an unverified explanation still leaves the cards intact;
- latency: first request separately (cold start), then p50/p95 over the warm remainder. With
  about 40 questions these are small-sample descriptive numbers.

Answer correctness (metric, unit, window, provider, direction of change, caveats) is graded by
hand with `rubric.md`; the script writes a grading sheet with one row per question.

## Reporting

`uv run python eval/summarize_runs.py` prints one Markdown row per run directory under
`.local/eval/` from its `summary.json`. Tables in `RESULTS.md` are copied from that output, not
typed by hand, so the counts can be re-derived from the raw summaries at any time.

## Routed multi-turn diagnostics

The separate [routed evaluation guide](../../../docs/assistant-routed-evaluation.md) describes
63 scenarios for the current intake, clarification and execution guards. Run
`python scripts/eval_routed.py --validate-only` from api-service to validate the committed set.
This diagnostic suite does not replace or silently update frozen baseline prompts.

## Multilingual Assistant and Journal journeys

The tool-question and multi-tool banks contain 90 and 5 cases respectively.
[Multilingual journeys](assistant_multilingual_journeys.synthetic.jsonl) add 18 scenarios
with 25 user turns across English, Chinese, Spanish, Italian and French. Each scenario
gets its own synthetic account. The evaluation date is December 2, 2026 in New York.
Cases exercise mixed meals and workouts, two dates in one turn, omitted dates, calf
mapping, unmapped exercises, readback, empty results, correction, undo, non-writes
and routing wearable questions back to the device tools.

From the API service directory, run `uv run pytest -q tests/test_multilingual_journeys.py`.
The bank check runs by default. Live cases require a dedicated `HEALTHOPS_TEST_DATABASE_URL`
with database name `healthops_test`, Vertex credentials and `HEALTHOPS_EVAL_VERTEX_PROJECT`.
The live tests call the authenticated FastAPI entry point through TestClient and Gemini
through Vertex. They compare the returned receipt and evidence against the persisted
dates, notes, activities, duration phrases and body regions. Read-only turns must leave
the database unchanged. Wearable cases use a seeded heart-rate sample and grade its
date and value on the evidence card. Report live scenario scores separately from the
historical suites.

[Workout-date journeys](workout_metric.synthetic.jsonl) add 10 two-turn cases in the same
five languages. Each case logs an activity through the Assistant, seeds a wearable reading
on the expected target date, a different reading on an unrelated date and a pre-window
baseline, then asks about the workout. The assertions check the selected training dates,
same-day or next-day alignment, observed value and baseline. Run
`uv run pytest -q tests/test_workout_metric_journeys.py` with the live settings above.
A separate PostgreSQL regression checks visitor isolation, duplicate workouts on one day,
a missing observation and a genuine zero, using a scripted model decision.

## Tool questions, compound questions and conditional analyses

[`tests/test_journal_banks_live.py`](../tests/test_journal_banks_live.py) scores the 90 tool
questions and the 5 compound questions live. Every tool question runs on a fresh synthetic
account with one deterministic two-channel history (2026-10-01 to 2026-12-02) and four
journal entries; compound questions seed only their own fixture.

[Conditional analyses](conditional_analysis.synthetic.jsonl) add 10 cases for the Deep Agents
path: a trigger metric and direction, one or two named follow-up metrics, and a fixture in
which the trigger holds for some, none or one of two sources. One case has no baseline data
and one also asks a public definition. The `router` field holds the phrases a scripted router
quotes in the offline replay; the live run routes the question with Gemini.

## One run for all live banks

`uv run python scripts/eval_live.py` runs the five live banks (133 cases) and writes per-case
rows and a summary from `stats.py` to `.local/eval/live-<timestamp>/`. See
[Assistant evaluation](../../../docs/evaluation.md) for the settings, scoring rules and
records.
