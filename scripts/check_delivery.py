"""Check local MS5 blog/video assets; never publish or claim cloud acceptance."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def check_blog(path: Path) -> dict:
    """Count article prose, excluding the draft preamble and image descriptions."""
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"^---\s*$", text, maxsplit=1, flags=re.MULTILINE)
    if len(parts) != 2:
        raise ValueError("Blog must separate its draft preamble from the article with ---")
    article = parts[1]
    images = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", article)
    for image in images:
        if "://" in image or not (path.parent / image).is_file():
            raise ValueError("Blog images must be available local files for the review package")
    prose = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", article)
    prose = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", prose)
    words = len(re.findall(r"\b\w+(?:[’'-]\w+)*\b", prose))
    if not 600 <= words <= 800:
        raise ValueError(f"Blog has {words} words; expected 600-800")
    return {"words": words, "images": images}


def video_metadata(log: str) -> dict:
    """Parse FFmpeg's input summary after a successful complete audio/video decode."""
    container = re.search(r"Input #0, ([a-z0-9,]+), from", log)
    if not container or "mp4" not in container.group(1).split(","):
        raise ValueError("Video must be recognized as an MP4 container")
    duration = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", log)
    video = re.search(r"Stream[^\n]*Video:[^\n]*?\b(\d{3,5})x(\d{3,5})\b", log)
    if not duration or not video:
        raise ValueError("Video duration or dimensions unavailable")
    hours, minutes, seconds = map(float, duration.groups())
    seconds += hours * 3600 + minutes * 60
    width, height = map(int, video.groups())
    if min(width, height) < 720:
        raise ValueError("Video must have at least 720 pixels on its shorter side")
    # A local editorial tolerance, not an official allowance from the course.
    if not 355 <= seconds <= 365:
        raise ValueError("Video must be within the local 360 +/- 5 second review tolerance")
    if not re.search(r"Stream[^\n]*Audio:", log):
        raise ValueError("Narrated project video must contain an audio stream")
    return {"seconds": seconds, "width": width, "height": height, "audio_present": True}


def check_video(path: Path, ffmpeg: str) -> dict:
    if path.suffix.lower() != ".mp4" or not path.is_file():
        raise ValueError("Video must be an existing MP4 file")
    result = subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-xerror",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if result.returncode:
        raise ValueError("Full video/audio decode failed; inspect the media locally")
    metadata = video_metadata(result.stderr)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {**metadata, "sha256": digest, "bytes": path.stat().st_size, "decoded": True}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blog", type=Path, default=Path("docs/delivery/blog-draft.md"))
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = {
            "scope": "local-materials-only",
            "blog": check_blog(args.blog),
            "video": check_video(args.video, args.ffmpeg),
            "not_verified": [
                "Narrative accuracy and full human playback review",
                "Cloud application, automatic delivery and retraining",
                "Medium publication, final application URL and QR code",
                "Owner assessments and course submission",
            ],
        }
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"FAIL: {error}")
        return 1
    serialized = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    print(serialized, end="")
    print("PASS: local material checks only; final submission acceptance is not implied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
