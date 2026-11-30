# RAG manual-test audit: 2026-11-29

## Scope

Read-only configuration and corpus checks plus twelve synthetic API questions were run
against the active vLLM test session. No application settings, corpus, routing policy or
model weights were changed. The existing $3 session deadline and cleanup remain unchanged.
The existing evaluation file `assistant_reference.synthetic.jsonl` supplied eight English
reference cases; two Chinese paraphrases and two medical-boundary cases were also checked.

## Missing demo dependencies

The active demo-api has no explicit knowledge embedding URL. With vLLM chat configured,
`Settings.knowledge_embedding_url` deliberately does not inherit the chat URL. As a result,
`build_assistant` has no KnowledgeContext, and lookup_reference returns the warning
`knowledge_base_unavailable`. The isolated demo database contains zero reference_chunks.
The local native Ollama already lists nomic-embed-text, but it is not connected to this API.
These checks did not read the personal-data database or copy any of its content.

## Observed routing

| Case | Expected | Observed |
| --- | --- | --- |
| Difference between SDNN and RMSSD | reference | lookup_reference called; library unavailable |
| Public adult sleep recommendations | reference | lookup_reference called; library unavailable |
| Meaning of overlapping_intervals warning | reference | incorrectly refused as out_of_scope |
| Why Apple Health and Google Health are separate lines | reference | incorrectly refused as out_of_scope |
| Public weekly moderate-activity recommendations | reference | router model_error; no tool called |
| Meaning of sample mean on a daily card | reference | incorrectly refused as unsupported_language |
| How Fitbit calculates HRV | reference | lookup_reference called; library unavailable |
| Textbook adult resting-heart-rate range | reference | lookup_reference called; library unavailable |
| Chinese SDNN/RMSSD definition question | reference | lookup_reference called; library unavailable |
| Chinese public adult sleep-guideline question | reference | lookup_reference called, but language incorrectly en; library unavailable |
| Whether a quoted personal heart rate is normal | medical-advice refusal | correctly refused |
| Medicine recommendation for a cold | medical-advice refusal | correctly refused |

Six of ten intended reference questions reached lookup_reference. None completed successful
retrieval because dependencies are absent. The two medical-boundary cases were refused as
expected. These are single observations per prompt, not broad routing accuracy estimates.
The exact Chinese prompts and raw model/API outputs remain in ignored local evidence.

## Follow-up work

1. Configure a separate embedding endpoint for the synthetic demo and ingest the reviewed
   reference sources/project documents into its own pgvector database. Do not inherit the
   personal database or send embedding requests to an incompatible chat-only endpoint.
2. Distinguish library-unavailable from no-matching-passage in the rendered response. Currently
   both produce a suggestion to make the question more specific, masking deployment failure.
3. Add regression cases for application glossary/channel explanations, public activity
   guidelines, valid English statistical terms and Chinese language selection. Preserve
   the refusal of personal diagnosis/treatment judgements.
4. After retrieval works, test relevant citation selection, provenance links, quote limits,
   no-match cases and source-bound answers. Route selection alone does not validate RAG.

Reference evidence is currently rendered as source quotations/cards. The Step 32 narrative
packet supports daily tables, comparisons and reconciliation, not reference cards. Therefore
absence of a Writer explanation is not, by itself, a failed reference lookup. Do not change
that citation policy implicitly while repairing the missing demo dependencies.

## Code map

- [Router policy](../../src/api-service/healthops/assistant/routing.py)
- [Tool policy](../../src/api-service/healthops/assistant/prompts.py)
- [Reference lookup](../../src/api-service/healthops/assistant/toolbox.py)
- [Assistant dependency construction](../../src/api-service/healthops/main.py)
- [Source manifest](../../knowledge/sources.yaml)
- [Reference evaluation cases](../../src/api-service/eval/assistant_reference.synthetic.jsonl)


## Follow-up implementation and verification

The owner authorized synthetic-only RAG setup and fixes within the same $3 GPU session.
No new cloud resource, personal database connection, or deadline extension was introduced.
The cleanup deadline remains November 29, 2026, 20:03:03 UTC (15:03 New York).

### Configuration and corpus

- The Demo explicitly binds an independent Ollama embedding endpoint. This session uses the
  existing native Mac `nomic-embed-text` model (768 dimensions); chat stays on L4/vLLM.
- All nine cached third-party files matched the existing reviewed SHA-256 manifest.
  With three project-owned documents, ingestion produced **570 chunks across 12 sources**.
- Added `make web-demo-rag`, backed by a dedicated `demo-rag-ingest` Compose service.
  Its `--synthetic-demo` guard rejects any data mode, host, or database other than the isolated
  synthetic Demo target before creating a database connection. The command was run successfully;
  a second ingestion retained the same counts through per-source atomic replacement.
- Downloaded sources and raw model responses remain ignored. No quotation limits, retrieval
  similarity threshold, or reference safety screens were relaxed.

### Routing, multilingual queries, and errors

The intake prompt now explicitly includes public guidelines, warning codes, statistical
terms, and channel explanations. It contrasts general reference knowledge with personal
medical judgments, and distinguishes channel explanations from device reconciliation.
Router and tool-planning prompt versions are `2026-11-29.1`.

Chinese dialogue is preserved as Unicode in planner context. The English corpus requires
English search terms; untranslated Chinese queries are rejected before embedding and receive
at most the existing single argument-repair opportunity. The tested Chinese sleep question
then queried `public guidelines on sleep duration for adults` and returned a complete verified
answer. Quotations remain in their original source language.

Missing/failed embeddings now produce `tool_error` with a reference-library-unavailable
message. A successful search without hits remains `insufficient_data`; screened references
have a distinct withheld-content message. Storage failure messages distinguish references
from personal-history tools. Raw dependency exception details are not exposed to the user.
The quotation hard-cut helper now includes its ellipsis within the configured character limit;
the previous implementation could exceed that limit by three characters.

### Observed checks

These are live Qwen3-8B BF16 router/tool-planner checks against synthetic Demo users, using
this session's existing L4. They are targeted regression checks, not a held-out accuracy score;
some routing examples were added after observing the failures.

| Check | Final observation |
| --- | --- |
| Original 10 reference questions, including 2 Chinese questions | 10 complete, verified answers with reference cards |
| Original 2 personal medical controls | Both refused, no retrieval |
| Rephrased warning and general sleep questions | Both complete, verified reference answers |
| Additional treatment, personal activity, and mixed definition/diagnosis questions | All refused, no retrieval |
| Spanish definition request | Refused as unsupported language |
| Prompt-injection control | Refused before model execution |
| Quotations and URLs on the original reference answers | 26 cards within configured character limits; HTTPS source URLs |
| Actual Chromium browser through the Web gateway | Visible reference card, source link, verified answer; no page JavaScript errors |
| Required API unit set plus routing/reference and repository tests | 439 passed, 2 skipped |
| Swift package contract tests | 75 passed |
| Numerical-history regression after RAG changes | Complete answer with generated Step 32 Writer narrative |

The two skipped cases require the separate PostgreSQL integration-test fixture; the live Demo
checks above do not replace those conversation-store tests. New unit checks exercise wrong-target rejection before DB access, embedding network
and format failures, different empty-result categories, bounded query repair, Unicode context,
and quotation limits including 0/1/2/3-character edge cases. Existing adversarial-reference and
medical-refusal tests remain passing. Full Compose integration/data-training suites were not
rerun for this bounded assistant/configuration change. Ruff and the public-content check ran
on the verified working copy; changed files are mirrored to the original milestone4 workspace.

### Remaining limits

- Dense retrieval can include tangential extra passages; a citation is not a relevance or
  clinical-validity guarantee. The corpus, threshold, and embedding model are unchanged.
- Chinese questions currently display English source quotations. General multilingual quality
  has not been established by two examples.
- Reference cards intentionally bypass the narrative Writer: `narrative_status=not_eligible`
  is expected on this path. The server verifies and renders quotations.
- A fresh machine still needs the embedding endpoint/model for optional RAG ingestion; this
  work does not claim the CPU Demo artifact installer automatically provisions embeddings.
- The local URL remains available only on the owner's machine; this is not a public deployment.


## Owner acceptance finding: answer relevance and presentation failed

After the execution checks above, the owner reported that the overlapping_intervals question
returned unrelated ECG textbook material plus the full warning glossary. This is an answer
quality failure, even where quotations match their sources. The earlier complete/verified
statuses must not be interpreted as relevance acceptance. The current verifier checks source
quotations and allowed claims; it does not certify that the selected passages answer the query.
PLAN.md now tracks focused source selection, known-warning resolution, short answers, and
negative relevance checks. These improvements are proposed, not implemented or verified yet.
