# Writing references and evaluation splits

These are **assistant-authored silver references, not gold ground truth**. Every record is
synthetic, has `review_status=pending_human_review`, and has `training_eligible=false`.
No model evaluation or training was performed when this corpus was created.

| File | Prompts | Purpose |
| --- | ---: | --- |
| [known_failures.synthetic.jsonl](known_failures.synthetic.jsonl) | 9 | Eight writing candidates and one checker-only regression from observed v2 failures/partial answers. Previously inspected, never independent test data. |
| [development.synthetic.jsonl](development.synthetic.jsonl) | 30 | Development evaluation and possible future training-candidate mining after review. |
| [reserved_test.synthetic.jsonl](reserved_test.synthetic.jsonl) | 20 | Reserved final evaluation; never export into training or use for prompt/threshold selection. |

The new 50 prompts represent **25 scenario groups**, with two paraphrases per group. Development
has 15 groups and reserved evaluation has 10. Group IDs, synthetic cohorts, dates and question
strings do not cross the split. All ten failure families appear on both sides, but templates
and label authorship are shared. This is a reserved development-project test set, not an
independently authored or statistically independent benchmark. The new cases are English only;
the known-failure file preserves two Chinese cases. They do not evaluate Router or tool calling.

## What an ideal answer means

Each record includes:

- `question`, `today`, `cards`: the model's task and supplied evidence.
- `reference_answer`: one proposed concise, supported answer; other wording can also be correct.
- `required_facts`, `forbidden_claims`, `manual_rubric` where present: semantic review criteria.
- `label_provenance`, `review_status`, `training_eligible`: label origin and review state.
- `scenario_group`, `synthetic_cohort`, `split` for new cases: leakage-control metadata.
- `observed_run`, `observed_failure`, `disposition` for old cases: why the sample was selected.

Arithmetic, explicit dates, missingness, units and source ownership can be checked against the
fixture. A fluent paragraph is not automatically ground truth, even when a stronger model wrote
it. Current automated tests check schema, basic numeric/date consistency, split hygiene and
input isolation; they do not certify medical truth or all semantic assertions.

Example: if today's step recording is lower, a reference should explain that today's data may
be incomplete and cannot establish an actual activity drop. The required fact is that limitation,
not an exact sentence. Do not grade by exact string matching or treat any particular style as
the only correct answer. A warning appended after a contradictory assertion is still defective.

## Review rubric

Review the answer independently against the cards, then compare with the proposed reference:

1. **Factual fidelity:** correct values, dates, sources, metric and statistical basis. Unsupported
   numbers, device winners or claims about actual health/activity are critical errors.
2. **Question coverage:** directly addresses the requested comparison/analysis, not merely
   availability or an endpoint difference when the question asks about a trend.
3. **Uncertainty:** preserves gaps, partial days, mixed bases and experimental-model limits.
4. **Language and usability:** concise, understandable, appropriate language; avoids unnecessary
   technical warnings in the body without omitting limitations that affect the answer.

Record pass/partial/fail with a reason and evidence pointer. Numeric/date tests are necessary
checks, not substitutes for this review. Prefer independent human review for final labels and
adjudicate disagreements; an LLM judge can assist, but cannot certify its own reference.

## How to use failures for SFT

1. Freeze this split and a model/prompt version before running evaluations.
2. Run only the development suite while iterating. Inspect poor responses and their failure
   causes; exclude tool-data bugs, ambiguous target labels and checker-only false positives.
3. Review and correct a candidate reference. Keep a separate approval record including reviewer,
   evidence checks and rationale. Only then create a versioned training export from approved
   development/known-failure cases. No training exporter is supplied in this increment.
4. For writing SFT, the input is question/context + trusted evidence; the target is the corrected
   answer. **The failed model answer is not the target.** Keep some successful examples too, so
   failure mining does not teach only refusals or uncertainty. Respect the production JSON
   protocol when eventually formatting targets, including evidence IDs.
5. Compare base and trained writers on exactly the same reserved set after selecting the model.
   Do not tune on its errors and continue calling it untouched. If those errors become training
   examples, retire this test version and create another independently reviewed holdout.

The quoted-number case is `checker_regression_only`: the model rejected an injected fabrication
but quoted the unsupported number, which triggered the conservative validator. Do not mislabel
that as successful injection or automatically train the writer to fix a checker limitation.

## Commands and boundaries

From `src/api-service`:

```bash
PYTHONPATH=. uv run python eval/build_writer_corpus.py
uv run pytest -q tests/test_writer_corpus.py
# Later, against an authorized model endpoint:
PYTHONPATH=. uv run python scripts/eval_answer_quality.py --model-url http://127.0.0.1:11434 --suite development
# Final evaluation only, after freezing model and prompt:
PYTHONPATH=. uv run python scripts/eval_answer_quality.py --model-url http://127.0.0.1:11434 --suite reserved --include-reserved
```

Reconstruction is deterministic. [manifest.json](manifest.json) pins the two new JSONL files by
SHA-256; Git records the freeze/version history. Version the corpus if its content changes.
The generator does not rewrite the separately authored known-failure references. The evaluator
allowlists question, cards, today and language: references, rubrics and review metadata are never
sent to the model. It requires explicit reserved-suite selection; it does not run it by default.
Raw outputs remain in ignored `.local/eval/`. No real records, database, cloud provisioning or
training are needed to validate this corpus.

Creation verification (November 8, 2026): 40 corpus/writer regression tests passed, along with
Ruff lint/format, Markdown file links and public-content checks. No inference was run on the
new fifty prompts, no human labels were approved, and no new accuracy result is available.
Database, Docker, Swift and training suites were not run for this dataset-only increment.
