"""Offline tests exercise the 133-case release manifest and eval_live record format."""

import json
import shutil

import pytest

from scripts.eval_live import writer_settings
from scripts.pass_at_k import aggregate, case_manifest, main


def run_dir(root, trial, *, fail=(), **overrides):
    folder = root / f"run-{trial}"
    folder.mkdir()
    rows = [
        dict(id=key, group=group, passed=key not in fail, latency_s=[1.2, 1.3], failure="private")
        for key, group in case_manifest().items()
    ]
    if trial % 2:
        rows.reverse()
    summary = dict(
        revision="abc1234",
        started_at=f"2026-12-10T00:{trial:02}:00+00:00",
        backend="vertex",
        model="example",
        thinking=None,
        narrative_enabled=True,
        writer_model="example",
        writer_backend="vertex",
        narrative_timeout_seconds=30.0,
        prompt_version="1.0",
        router_version="1.0",
        cases=len(rows),
        cases_in_banks=len(rows),
        passed=len(rows) - len(fail),
        excluded=[],
        selection=None,
    )
    (folder / "summary.json").write_text(json.dumps(summary | overrides))
    (folder / "cases.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    return folder


def test_writer_follows_fixture_settings_and_model_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr("scripts.eval_live.ROOT", tmp_path)
    monkeypatch.setenv("HEALTHOPS_EVAL_MODEL_BACKEND", "vertex")
    monkeypatch.setenv("HEALTHOPS_EVAL_MODEL_NAME", "chat")
    monkeypatch.delenv("HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED", raising=False)
    monkeypatch.delenv("HEALTHOPS_ASSISTANT_WRITER_MODEL_NAME", raising=False)
    monkeypatch.setenv("HEALTHOPS_ASSISTANT_WRITER_MODEL_BACKEND", "ollama")
    monkeypatch.setenv("HEALTHOPS_ASSISTANT_NARRATIVE_TIMEOUT_SECONDS", "20")
    assert writer_settings() == {
        "narrative_enabled": False,
        "writer_model": "chat",
        "writer_backend": "vertex",
        "narrative_timeout_seconds": 20.0,
    }
    (tmp_path / ".env").write_text("HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED=false\n")
    monkeypatch.setenv("HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED", "true")
    monkeypatch.setenv("HEALTHOPS_ASSISTANT_WRITER_MODEL_NAME", "writer")
    assert writer_settings() == {
        "narrative_enabled": True,
        "writer_model": "writer",
        "writer_backend": "ollama",
        "narrative_timeout_seconds": 20.0,
    }


def test_five_runs_are_joined_by_case_not_row_order_or_request_count(tmp_path, capsys):
    never, once, four = list(case_manifest())[:3]
    paths = [run_dir(tmp_path, i, fail=[never, four if i == 0 else once]) for i in range(5)]
    assert main([str(p) for p in paths]) == 0
    output = capsys.readouterr().out
    assert "private" not in output
    report = json.loads(output)
    assert report == aggregate(paths[::-1])
    overall = report["overall"]
    assert overall["cases"] == 133
    assert overall["trials"] == 665
    assert overall["mean_pass_rate"] == pytest.approx(655 / 665)
    assert overall["pass@5"] == {"count": 132, "rate": 132 / 133}
    assert overall["pass^5"] == {"count": 130, "rate": 130 / 133}
    assert overall["mixed_cases"] == 2
    assert report["mixed_pass_counts"] == {once: 1, four: 4}
    assert report["never_passed"] == [never]
    assert [run["passed"] for run in report["runs"]] == [131] * 5
    assert len(report["groups"]) == 5
    assert sum(group["pass^5"]["count"] for group in report["groups"].values()) == 130


def test_single_run_and_perfect_or_zero_cases(tmp_path):
    path = run_dir(tmp_path, 1, fail=list(case_manifest()))
    overall = aggregate([path], k=1)["overall"]
    assert overall["pass@1"] == overall["pass^1"] == {"count": 0, "rate": 0}
    paths = [run_dir(tmp_path, i) for i in (2, 3)]
    perfect = aggregate(paths, k=2)["overall"]
    assert perfect["pass@2"] == perfect["pass^2"] == {"count": 133, "rate": 1}


@pytest.mark.parametrize(
    "changes",
    [
        {"revision": "abc1234+uncommitted"},
        {"revision": "def5678"},
        {"model": "alternative"},
        {"backend": "ollama"},
        {"thinking": "false"},
        {"narrative_enabled": False},
        {"narrative_enabled": "true"},
        {"writer_model": "other"},
        {"writer_backend": "other"},
        {"narrative_timeout_seconds": 10.0},
        {"prompt_version": "2.0"},
        {"router_version": "2.0"},
        {"selection": "conditional"},
        {"excluded": ["lookup_reference"]},
        {"passed": 132},
        {"cases": 134},
    ],
)
def test_mismatched_or_partial_runs_fail_closed(tmp_path, changes):
    with pytest.raises(ValueError):
        aggregate([run_dir(tmp_path, 1), run_dir(tmp_path, 2, **changes)], k=2)


@pytest.mark.parametrize("defect", ["duplicate", "missing", "id", "group", "passed"])
def test_corrupt_or_incomplete_rows(tmp_path, defect):
    path = run_dir(tmp_path, 1)
    cases = path / "cases.jsonl"
    lines = cases.read_text().splitlines()
    if defect == "duplicate":
        lines[1] = lines[0]
    elif defect == "missing":
        lines.pop()
    else:
        lines[0] = json.dumps(json.loads(lines[0]) | {defect: "false"})
    cases.write_text("\n".join(lines))
    with pytest.raises(ValueError):
        aggregate([path], k=1)


def test_insufficient_runs_or_reused_results(tmp_path, capsys):
    path = run_dir(tmp_path, 1)
    copy = shutil.copytree(path, tmp_path / "copy")
    with pytest.raises(ValueError, match="duplicate run"):
        aggregate([path, copy], k=2)
    with pytest.raises(SystemExit) as exc:
        main([str(path)])
    assert exc.value.code == 2
    assert not capsys.readouterr().out
