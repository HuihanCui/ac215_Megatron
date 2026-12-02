# Milestone 4 closeout

## December 2 review of the Vertex demo

The [course rubric](https://harvard-iacs.github.io/2026-AC215/milestone4/) requires a desktop browser, local API, containerized services, CI, automated tests and a coverage report. GKE autoscaling and deploy-on-merge belong to Milestone 5.

| Deliverable | Evidence | Qualification |
|---|---|---|
| Application design | [Design document](application-design.md), [wireframes](app-mockup/README.md), data flow, sequence diagrams and [API contract](api-contract.md) | The browser and iOS have different capabilities. |
| Frontend, API and local startup | [Vertex Compose instructions](../src/web-frontend/README.md), [browser answer through the local gateway](screenshots/web-demo/vertex-reconciliation.png) | One command after Docker, Google ADC and project access are available. Gemini inference uses Vertex remotely. The trained reconciliation model runs inside the local API. Project vector retrieval needs a separate corpus. |
| CI and automated tests | [GitHub Actions](../.github/workflows/ci.yml), [successful baseline run](https://github.com/HuihanCui/ac215_Megatron/actions/runs/46853095427) | Push and PR checks build containers, lint, run unit, API integration and browser system tests, and publish reports. The API coverage gate is 70%, above the required 50%. Native Swift tests run separately on macOS. |
| Test documentation | [Testing guide](testing.md) | Includes prerequisites, commands and the distinction between scripted routing and live inference. |
| Course handoff | The course requires the milestone4 commit hash on Canvas by December 1 at 10 PM ET and a 15-minute TF presentation with slides and Q&A. | Canvas submission and presentation completion could not be verified from the repository. |

During this review a Chromium session opened the local Vertex demo and clicked the new examples. With no leg workout logged last week the short sleep question reported the missing workout. The device question returned a reconciliation card for December 1 with 6,417 Apple Health steps, 6,610 Google Health steps and a trained median estimate of about 6,537 steps. The estimate describes the synthetic model output.

The iOS simulator build launched. Overview and Ask are native screens. The app also has Setup for HealthKit authorization and syncing. Its Ask screen has the four editable examples and a reconciliation evidence view. The Web demo additionally provides the Workouts & meals calendar, body map and entry details. Native feature parity and an on-device HealthKit sync are separate checks from the required desktop browser journey.

## November 26–28 historical record

Checked against the [official MS4 requirements](https://harvard-iacs.github.io/2026-AC215/milestone4/)
on 2026-11-26. This records observed local behavior and remaining submission tasks, not an
assertion that the team has submitted the milestone.

The historical runs below used v1 fixed dates. The current Demo uses a rolling 30-day v2
window; see [dates and replay](../src/web-frontend/README.md#dates-and-replay).

## CPU container entry update (2026-11-28)

The standard `make web-demo` now uses [the CPU overlay](../compose.web-demo-cpu.yml):
a pinned Ollama image, two cached model volumes, and an artifact initialization job from
the API image. Host Ollama and manually copied weights are no longer part of this entry.
The complete Step 32 Writer and accepted reconciliation model remain required; failed
verification does not enable a substitute. The [local CPU model smoke](evidence/ms4-cpu-bootstrap-20261128.md) passed in 192.392 seconds
using a temporary local mirror and empty model volumes. Public artifact publication and
anonymous fresh-volume verification remain pending. See [current prerequisites](../src/web-frontend/README.md#start-and-explore).
The historical evidence below used native Mac Ollama and must not be interpreted as a
measurement of the new CPU container entry.

## Historical acceptance evidence

`make web-demo` built the API and browser images, ran migrations, reused the existing synthetic
account and date manifest, and finished a real model question through the browser gateway.
Initialization reported 231 received, zero inserted and 231 duplicates: replay preserved history.
The question asked about resting-heart-rate changes from 2026-11-18 through 2026-11-24.
It returned `answered`, `complete`, two evidence cards, `qwen3:8b` as the routing/tool model and
`healthops-writer-focused16-step32:q4_K_M` as the generated answer Writer. API time was
47,508.467 ms in the first smoke run. The final run from the original working directory also
passed with the same model/status/card contract, at 44,909.285 ms. This is an integration observation, not a latency benchmark
or a general answer-quality evaluation. No cloud VM or personal database was used.

The desktop working copy had iCloud-dataless source files that stalled Git, Python and Docker
context reads. Tests and the first complete startup were run from a temporary checkout of the
pushed branch plus this increment outside the synced folder, using the same isolated demo
volume and copied synthetic account state. No stash was applied or dropped. The original working directory also contained a historical
nested `.local` directory; recursive Docker exclusions now keep such artifacts out of both
application build contexts. After hydration and this exclusion fix, the original-directory
`make web-demo` completed successfully.

| Requirement | Evidence / status |
|---|---|
| Desktop frontend and API | Overview, Ask, automatic demo entry, clarification, evidence, loading/error/empty states; [web README](../src/web-frontend/README.md) |
| One-command local application | `make web-demo`; prerequisites and verified private Writer artifact are explicit; [Makefile](../Makefile) |
| Architecture, wireframe, flows, sequence, API contract | [Application design](application-design.md), [earlier wireframe](app-mockup/README.md), [API contract](api-contract.md) |
| Containerization | Dedicated `web-demo` Compose profile; host-native Ollama on macOS; API and frontend images built successfully |
| Automated testing | 814 API tests passed, 7 optional-dependency skips, 89.96% API coverage; 31 gateway tests, 12 browser tests, 5 JavaScript tests, 51 repository/script tests passed locally |
| CI | Previously pushed commit `fc592393b1b617d60c442748baebaf7745b97dcf`: [all 10 jobs passed](https://github.com/HuihanCui/ac215_Megatron/actions/runs/45764061391). This closeout increment needs its own push and CI run |
| Test documentation | [Testing guide](testing.md), including scripted versus live-model boundaries |
| Current browser evidence | [Overview](screenshots/web-demo/overview.png) and [real Step 32 answer](screenshots/web-demo/real-step32-answer.png), synthetic-only screenshots |

## Remaining handoff items

1. **First reviewer machine:** distribute the verified Step 32 artifact through an approved
   team artifact channel and test installation on that machine. The local import path is
   implemented, but a fresh-machine download/distribution workflow is not. Do not describe
   this repository as sufficient by itself to download private weights.
2. **Presentation:** prepare/rehearse the 15-minute team slides. No committed MS4 slide deck
   was found in the repository; a deck in Drive or another location has not been audited.
3. **Submission:** commit/push this reviewed increment to `milestone4`, check the new CI run,
   and submit the full commit hash on Canvas by the official deadline. This work does not
   perform a commit, push or Canvas submission.
4. **Scope disclosure:** the browser demo exercises synthetic history and the real fine-tuned
   Writer. The updated local demo additionally mounts the verified accepted reconciliation
   checkpoint and has a real assistant replay. It does not install the reference corpus;
   reference card rendering tests do not prove live RAG support in this demo profile.
   Confirm the team's presentation covers the earlier components and this limitation.

Figma export is not required for this acceptance: the existing wireframe plus current local
UI/screenshots are the reviewable design. No saved Figma screen is claimed. iOS remains the
native development/HealthKit entry point, separate from the synthetic browser milestone demo.
vLLM migration and Kubernetes/CD remain later work.
