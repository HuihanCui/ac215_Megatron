# Reference trust boundary

Retrieved text and metadata are untrusted content. `reference_safety.py` screens known
instruction-override, role-spoofing, credential-request and executable-tool patterns after
Unicode normalization, including zero-width format characters. It also rejects unsafe URL
schemes and URL credentials. It is a conservative rule screen, not a complete injection
classifier; paraphrases, encoded attacks and benign instructional quotations remain limitations.

`lookup_reference_tool` screens full chunks before quotation truncation. The assistant screens
the result again before evidence is accumulated. Cards and claim verification provide additional
checks so a different retrieval adapter cannot bypass the rendering boundary. Filtering copies
the input and does not edit stored sources. Rejected passages are omitted, never rewritten.
If all passages are withheld, the answer explicitly reports that condition. Mixed results keep
only accepted passages and preserve a `reference_content_blocked` warning.

The model receives reference evidence IDs and supported claim types, not retrieved prose,
titles, URLs or echoed queries. Selection therefore relies on retrieval ranking rather than
model-based passage interpretation. Source text remains available to the server for quotations.
Normal quotation limits still apply. This trades semantic passage selection for a narrower model
input surface; retrieval relevance must be evaluated separately.

`explanation_status=verified` continues to mean that claims match their evidence. Reference cards
and the native UI explicitly distinguish source matching from safety or medical validity.
No claim is made that all accepted passages are safe. Corpus review, provenance controls,
live-model attack evaluations and normal-reference controls remain necessary.

Validation: 20 synthetic reference-safety cases cover attacks, benign controls, mixed results,
metadata, links, direct verifier bypass, full-chunk screening and an acknowledged rule bypass.
The isolated API suite passed 370 tests with 5 skips; Swift passed 60 tests and the simulator
app compiled. These checks do not measure a live model's injection success rate.

Reference: [OWASP prompt injection prevention](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html).
