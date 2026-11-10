# Chat presentation and Chinese sleep-unit review

## Change

The iOS Ask view presents questions and clarification replies as smaller right-aligned
bubbles. Assistant prose is left-aligned without a bubble. Clarification prompts wrap in
full, use subheadline text, and omit repeated status chips and disclaimers. Account details,
completed-answer data status and disclaimers remain expandable. Explanation provenance
and fallback notices remain visible; this UI does not upgrade generated text to verified text.

`ChatView.swift` owns the presentation. `AssistantConversation` and `AssistantModel` still
send the original user text and server-issued continuation, preserve source-labelled history
when switching channels, and invalidate history on identity changes. Completed history
remains in memory rather than durable storage.

## Verification

- `swift test`: 71 tests passed, including channel-switch history, stale-response rejection,
  clarification checkpoint scope and expiry, and response presentation contracts.
- Repository policy tests: 43 passed; public-content, whitespace and touched Markdown
  destination checks passed. Backend unit and Compose integration suites were not rerun.
- Xcode Debug builds succeeded for Simulator and the connected iPhone 15.
- The actual SwiftUI views were inspected in Simulator using a temporary copy with explicitly
  synthetic dialogue. The injected preview is not part of the installed physical-phone build.
- The final device build was installed on the previously confirmed iPhone 15. Manual
  acceptance of the new layout remains with the owner.
- No API behavior, writer prompt, database schema or Cloud Run configuration changed.

## Synthetic writing probe

Three development accounts from synthetic-v0.2 were exercised through the authenticated
in-process API, live Qwen3-8B router/executor/writer and real SQL tools in the isolated test
DB. Initial Chinese sleep questions requested clarification. After the metric was supplied,
all three reached the writer and passed the existing evidence audit. Two answers used raw
seconds; the account without a recorded value correctly described missing data.

One observed completion was retained as an unapproved Chinese preference candidate, with
its exact writer messages, evidence and rejected JSON. The proposed chosen answer expresses
each source's duration in hours/minutes, discloses rounding, and preserves the recorded-interval
coverage limitation. Python Decimal independently checks the conversion. The existing export
checker flags the converted numbers as `unsupported_number`; the candidate remains blocked
from training export pending conversion-aware validation and independent human review.

The frozen training, validation and test datasets were not changed. These development probes
are not a holdout score or proof of bilingual retention. One Chinese pair cannot establish
post-training Chinese/English quality. Personal-data diagnostics stay private and are never
used as examples, fixtures or training records.
