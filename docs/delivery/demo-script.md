# Six-minute final demo storyboard

Status: a six-minute local draft was exported on November 26, before the GKE showcase existed;
the final submission video remains pending. Final export must be MP4 at 1280x720 or higher.
Record only synthetic accounts. Keep tokens, terminals containing credentials, personal app
screens and unrelated browser tabs out of frame. Record the cloud segments on the GKE showcase
at <https://8-232-168-238.sslip.io>, which continuous delivery updates from `main`; do not
present a local cluster as the cloud deployment.

| Time | Screen/action | Narration and evidence |
| --- | --- | --- |
| 0:00–0:35 | Title, automatic synthetic demo entry | Explain the problem: translating conflicting wearable histories into an answer whose evidence can be inspected. Identify the browser as the course demonstration and iOS as a separate app-development entry point. |
| 0:35–1:15 | Overview, available dates, zero/missing examples | Show the initialized date range and source labels. Explain why an absent reading is different from a measured zero. Do not imply synthetic observations are a real person's history. |
| 1:15–2:05 | Ask about one explicit resting-heart-rate window | Submit the actual question. Show a complete answer and the Gemini writer model it reports. If waiting is shortened during editing, label it; leave reported timing values intact. |
| 2:05–2:45 | Open the two evidence cards and request timing | Point to the endpoint values and computed change. Separate application elapsed time from the model-call timings. Explain that routing/tool execution and Writer generation have different responsibilities. |
| 2:45–3:25 | Architecture and data/ML flow | Show browser gateway -> API -> synthetic PostgreSQL, with Gemini on Vertex AI as the model dependency. Explain isolation from the real-data iOS environment. Show preprocessing, training, comparison and validation-gate stages. |
| 3:25–4:10 | Tests and CI run for the final commit | Show current GitHub Actions results, coverage above 70%, and a browser journey against the isolated test database. Use the final commit's results, not an earlier MS4 green run. Explain one meaningful failure-path test. |
| 4:10–5:00 | Verified cloud replica scaling and release evidence | Show the public URL, scale up/down, readiness and retained identity. Show the continuous-delivery run for `main` (images, evaluation gate, deploy) and the deliberate bad-image rollback report. Use the recorded GKE evidence. |
| 5:00–5:35 | ML candidate decision and artifact manifest | Show an actual gate report and the pipeline relationship. Explain validation-only selection, rejected smoke runs and pinned hashes. Distinguish tested control flow from measured acceptance of a trained candidate. |
| 5:35–6:00 | Limitations and final URL/QR | State the synthetic-only showcase scope, serving precision/concurrency comparison limits, the disabled automated retraining and remaining operational limitations. Display the showcase URL and QR code without credentials. |

## Capture checklist

- Final source SHA and current CI/CD run links are visible in the evidence index.
- The recorded question uses dates from `/demo-config`, not dates typed from an old recording.
- The answer is complete, `narrative_status=generated`, the reported writer model matches the
  showcase configuration, and evidence cards agree with the statement. Do not use a fallback
  answer as model evidence.
- Cloud TLS, allowed/denied network checks and manual scaling have completed before those shots.
- Promotion demonstration uses an observed candidate report; fixture acceptance is labeled if used
  to explain the gate, never presented as measured model quality.
- Export MP4, check duration close to six minutes, resolution >=720p, legible text and audio.
- Watch the full exported file. Record its SHA-256, duration, resolution and publication link.

## Local draft produced on November 26

An unpublished local draft is 360.02 seconds, 1280x720 at 24 fps, H.264 video with stereo AAC
audio. It includes an unmocked Chromium question to the real Step 32 Writer, two evidence cards,
request timings, architecture/test summaries, the observed GKE boundaries and explicit pending
gates. Narration uses the local macOS Samantha voice. Model waiting is retained at normal speed;
the browser clip pauses at its end. No token form is populated during recording.

The observed response has `narrative_status=generated` and `explanation_status=model_generated`.
Its visible label is **AI answer · review the evidence**. It must not be described as prose that
passed the stronger evidence-verification label used in scripted tests.

The export passed full video/audio decoding; sampled frames and full-resolution answer/title
frames were inspected, and narration durations fit all scenes. The draft predates the GKE
showcase and the continuous-delivery releases from `main`, so it shows neither. The showcase URL
and QR code now exist ([crosswalk](ms5-crosswalk.md)); a complete human playback review, current
cloud footage and publication are still pending. This draft does not complete the video requirement.

Draft SHA-256: `4d817c0a0b5227c2f235308535db1a448a72f402f8459f9139271fc259099be8`.
Video bytes and private capture logs remain in ignored local storage, not Git. No final public
video link exists yet.


The updated draft includes green branch CI and the clean-source accepted local model release,
code-only retention and recovery. The 119 repository tests and model acceptance shown there are
separate from the cloud delivery observed later. A first revision exceeded one narration segment;
the text was shortened and re-exported. All final narration fits, full decoding passed again, and the
updated contact sheet and full-resolution model-results frame were inspected.

The current frontend opens the synthetic demo automatically; the Account/token screen was
removed after the local draft recording. Refresh the entry shot before the final export.
