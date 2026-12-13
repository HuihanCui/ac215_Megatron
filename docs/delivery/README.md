# Final delivery preparation

Start with the [requirement crosswalk](ms5-crosswalk.md), then the
[submission checklist](submission-checklist.md). The review package is unpublished and uses
synthetic data. Preparing media does not establish cloud deployment or course submission.

## Repeatable local asset checks

Prerequisites: Python 3.11+ and FFmpeg on PATH. Run from the repository root:

```sh
make delivery-check
# Or select an export and an installed FFmpeg binary:
make delivery-check DELIVERY_VIDEO=/absolute/path/demo.mp4 FFMPEG=/absolute/path/ffmpeg
```

The default MP4 is a local export under `.local/delivery-video/`; it is not distributed in Git.
Missing exports or FFmpeg fail clearly. `scripts/check_delivery.py` uses only local files and
subprocesses. It does not contact cloud services, publish content, or read account credentials.

The checker counts the article after the `---` draft separator, excluding image descriptions
and Markdown link destinations. Hyphenated terms count as one word. The December 12 draft has
633 words by this rule. A publishing editor may count words differently. The checker also
verifies that all three local images exist. Review the article again after team edits.

## Blog artwork and review

The full journal screenshot uses the local web frontend with the synthetic workout and two
meals from our Milestone 4 demo. The assistant workflow comes from slide 4 of that presentation. The [step-count evidence card](../screenshots/web-demo/vertex-reconciliation.png)
comes from the public demo with a synthetic account. Use the body map as the preview image.
Keep the captions and image descriptions with the corresponding images. Confirm the byline
and the short reconciliation section with the team, and omit the editorial preamble when posting.

FFmpeg decodes the complete first video/audio streams with decoding errors treated as failures.
The file must be recognized as MP4, contain audio, and have at least 720 pixels on the shorter
side. Duration must be 355-365 seconds. This five-second tolerance is a project review rule,
not a course-granted exception. Target exactly six minutes when editing. The output records
actual duration, dimensions, bytes and SHA-256; it does not establish narration or visual quality.

The machine-readable result is `.local/delivery/material-check.json`. It explicitly lists
unverified publication, cloud and owner-submission steps. Never treat an exit code of zero as
full MS5 acceptance. Review the complete video and every claim against the evidence index.

## Review package contents

Keep the MP4, copied article and all referenced images, material-check JSON, and a short README
in ignored `.local/delivery/review-package/`. Public code links and aggregated evidence may be
shared for review, but private cloud operation logs, tokens, model files and personal records
must not enter the package. A copied article remains a draft until published on Medium.

Current article: [blog draft](blog-draft.md). Video content: [storyboard](demo-script.md).
Cloud execution gaps: [capacity result](../evidence/cloud-capacity-20261126.md).
Contribution preparation: [evidence](contribution-evidence.md).
