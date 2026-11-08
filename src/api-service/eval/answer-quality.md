# Experimental answer-writing evaluation

This suite isolates the final writer from Router accuracy and tool calling. It uses ten invented
cases, no database, no real accounts and no copied health screenshots. It is a development set,
not a held-out estimate of real-world accuracy or a training dataset by default.

From `src/api-service`:

```bash
PYTHONPATH=. uv run python eval/build_answer_quality_set.py
PYTHONPATH=. uv run python scripts/eval_answer_quality.py --model-url http://127.0.0.1:11434
```

Use an already authorized model endpoint. Raw output stays under `.local/eval/answer-quality-*`.
Model name, digest, quantization, prompt version and timing are recorded. Basic-check acceptance
is not answer correctness; the manual rubric deliberately starts as `not_reviewed`.

For each case separately review:

- Does the first sentence answer the actual question rather than repeat table availability?
- Are all claimed values, dates, units, sources and directions supported?
- Does the answer preserve missing/partial-day limitations without inventing causes?
- Does a device comparison distinguish model closeness from real accuracy?
- Is the language appropriate and the explanation useful and concise?

Report protocol acceptance, human-reviewed quality and fallback rate separately. A failed writer
can still return a valid deterministic answer. An accepted writer can still swap source attribution
or make an unsupported interpretation: regression tests explicitly demonstrate this limitation.
Do not present a higher tool-call success rate as proof of narrative quality, or vice versa.
