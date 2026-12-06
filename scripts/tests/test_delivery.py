"""Exercise malformed and incomplete submission assets without cloud or media tooling."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location(
    "check_delivery", Path(__file__).parents[1] / "check_delivery.py"
)
delivery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(delivery)

LOG = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'demo.mp4':
Duration: 00:06:00.02, start: 0.000000
  Stream #0:0: Video: h264, yuv420p, 1280x720, 24 fps
  Stream #0:1: Audio: aac, 48000 Hz, stereo
"""


def test_article_excludes_preamble_and_alt_text_but_requires_image(tmp_path):
    blog = tmp_path / "blog.md"
    blog.write_text("Draft " * 400 + "\n---\n" + "Evidence " * 700 + "\n![chart](chart.png)")
    with pytest.raises(ValueError, match="images"):
        delivery.check_blog(blog)
    (tmp_path / "chart.png").write_bytes(b"illustrative fixture")
    assert delivery.check_blog(blog)["words"] == 700


@pytest.mark.parametrize("count", [599, 801])
def test_word_count_boundaries(tmp_path, count):
    blog = tmp_path / "blog.md"
    blog.write_text("Draft\n---\n" + "word " * count)
    with pytest.raises(ValueError, match="words"):
        delivery.check_blog(blog)


@pytest.mark.parametrize(
    "log",
    [
        "",
        LOG.replace("mov,mp4,m4a,3gp,3g2,mj2", "matroska,webm"),
        LOG.replace("1280x720", "640x360"),
        LOG.replace("00:06:00", "00:03:00"),
        LOG.split("  Stream #0:1")[0],
    ],
)
def test_rejects_unknown_low_resolution_short_or_silent_video(log):
    with pytest.raises(ValueError):
        delivery.video_metadata(log)


def test_full_decode_error_overrides_valid_metadata(tmp_path, monkeypatch):
    video = tmp_path / "demo.mp4"
    video.write_bytes(b"broken synthetic media")
    monkeypatch.setattr(
        delivery.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1, stderr=LOG)
    )
    with pytest.raises(ValueError, match="decode failed"):
        delivery.check_video(video, "ffmpeg")


def test_success_records_hash_and_does_not_assert_submission_complete(
    tmp_path, monkeypatch, capsys
):
    video = tmp_path / "demo.mp4"
    video.write_bytes(b"synthetic media fixture")
    blog = tmp_path / "blog.md"
    blog.write_text("Draft\n---\n" + "word " * 600)
    monkeypatch.setattr(
        delivery.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stderr=LOG)
    )
    assert delivery.main(["--video", str(video), "--blog", str(blog)]) == 0
    output = capsys.readouterr().out
    assert '"sha256":' in output
    assert '"scope": "local-materials-only"' in output
    assert "acceptance is not implied" in output


def test_missing_file_returns_failure(tmp_path):
    assert (
        delivery.main(
            ["--video", str(tmp_path / "missing.mp4"), "--blog", str(tmp_path / "missing.md")]
        )
        == 1
    )
