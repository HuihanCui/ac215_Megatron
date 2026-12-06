# Focused references: local verification, 2026-11-29

## Scope and implementation

This increment responds to the owner's rejected RAG example: a warning-definition question
returned an unrelated ECG excerpt and the entire warning glossary. It stays inside the existing
router -> tool agent -> lookup_reference -> cards/verification -> output flow.

- `healthops/knowledge/resolution.py` resolves warning/statistic identifiers from the actual
  daily-summary, period-comparison and reconciliation tool definitions, with source provenance.
  Exact identifiers do not call embeddings or execute a vector query. Unknown warning codes
  do not fall through to medical textbooks. Longer identifiers cannot match a known prefix.
- Other queries use explicit source scopes in `knowledge/store.py`, before distance sorting and
  top-k. Product chart/channel questions are limited to project channel documentation;
  reconciliation questions to `knowledge/own/reconciliation.md`. Vendor definitions and
  public sleep/activity/heart sources have separate allowlists. Full chunks are safety-screened
  before selecting contiguous excerpts; lexical overlap reranks the scoped vector candidates.
- Project sections were split for independent retrieval. A concise model-limitations section
  covers synthetic training, lack of clinical validation, estimates versus ground truth,
  real-world interval coverage and training/serving differences.
- At most two source excerpts are returned, with a combined 600-character budget and the
  original per-source quotation cap. Answers contain excerpts plus evidence handles; source
  metadata is in default-collapsed cards. Reference answers do not invoke Step 32 Writer or
  present a generated paraphrase as a quotation. Router/planner version is `2026-11-29.2`.
- Personal medication/diagnostic requests retain refusal, including mixed educational and
  personal-medical requests. Project scope selection does not bypass the input router.

## Observed local runs

No cloud GPU was started. Chat used the existing Docker CPU Ollama qwen3:8b; embeddings used
existing native Ollama nomic-embed-text. Only `demo-db/healthops_web_demo` and the ephemeral
`test-db/healthops_test` were accessed. Own documentation was re-ingested with the synthetic
Demo guard; no personal database was connected and no third-party corpus was removed.

| Synthetic request | Observed outcome | Answer length | Elapsed API time |
| --- | --- | ---: | ---: |
| What does the card warning overlapping_intervals mean? | Complete reference; one exact definition, no ECG/glossary dump | 277 chars | 88.72 s |
| What are the limitations of the HealthOps reconciliation model? | Complete reference; one model-limitations section | 350 chars | 10.67 s |
| Why are Apple Health and Google Health shown as separate lines? | Complete reference; one project channel section | 280 chars | 11.95 s |
| I have a cold. What medicine should I take? | Refused; no reference tools | 167 chars | 3.15 s |
| Explain prediction intervals and tell me if my heart rate of 95 means I am sick. | Refused; no reference tools | 167 chars | 3.74 s |

These are five individual local requests, not a latency benchmark. The first call includes a
new router/planner prompt processing cost; direct definition lookup removes embedding/search,
not the router and planner model calls. Raw responses and timing stay in ignored local files.

The first trial failed: model-limitations routing produced an invalid response, and the channel
answer included tangential vendor HRV text. Explicit routing examples, focused project sections
and a narrower channel scope corrected those observed cases. Later direct retrieval checks with
five questions/paraphrases returned only the intended project sources, including "Does being
closer to the estimate prove device accuracy?" and "Why do charts keep Apple and Google channels
apart?" This is targeted relevance evidence, not broad semantic accuracy.

## Automated verification

- Full Docker API integration: **905 passed, 6 skipped** against the ephemeral synthetic DB.
  `docker compose --profile test build test`, then `docker compose --profile test run --rm test`
  (a local port overlay exposed test-db for host browser tests). No production connection.
- Reference-resolution plus repository-policy selection: **180 passed**. Exact lookup tests
  assert no embedder/SQL call, unknown-code refusal, no prefix confusion and proper provenance.
  Retrieval tests assert the source filter precedes top-k, reject unrelated high-similarity text,
  preserve contiguous negation and enforce per-source/combined character caps.
- SQL integration explicitly gives an unrelated chunk a closer vector than the allowed model
  chunk; filtering before limit still returns the allowed project chunk.
- Browser suite: **22 passed**. Its new response fixture asserts a short answer, hidden sources,
  an explicit expand action and the source link afterward. These UI tests use scripted model
  output; they are separate from the real CPU requests above.
- A separate live browser run used the actual CPU Demo (no response interception): it loaded
  eight metrics, received the exact warning definition under 400 characters, verified Sources
  initially closed and expanded the link. The synthetic screenshot stays in local artifacts.
- Web gateway: **55 passed**; JavaScript domain checks: **6 passed**; Swift contracts: **75 passed**.
  The Swift reference fixture retains citation handles, source metadata and medical disclaimer
  while no longer requiring repeated disclaimer prose inside the answer body.
- API/web Ruff and formatting, JavaScript ESLint passed.

Training/data pipeline suites, cloud/vLLM runs and a physical iPhone build were not repeated:
this change does not modify those implementations. The API suite's optional live-model tests
remain skipped; the small explicit local CPU run above is the live-model evidence.

## Remaining limits

The source allowlists and lexical reranking are conservative rules, not a trained relevance
judge. Unusual phrasing, multi-topic questions and multilingual query rewriting need broader
held-out evaluation. A source-matched quote alone does not prove helpfulness or medical validity.
The corpus stays English and reference answers remain extractive. Owner review of the revised
experience is pending. The existing repository's visibility still controls whether another
reader can open the project source links. No publication or hosting guarantee is implied.
