"""The live evaluation runner refuses to start, and calls nothing, without its settings."""

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts/eval_live.py"


def run(*args, **env):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", **env},
    )


def test_check_lists_every_missing_setting():
    result = run("--check")
    assert result.returncode == 1
    assert "missing  HEALTHOPS_TEST_DATABASE_URL" in result.stdout
    assert "missing  HEALTHOPS_EVAL_VERTEX_PROJECT" in result.stdout
    assert "lookup_reference cases need HEALTHOPS_KNOWLEDGE_EMBEDDING_BASE_URL" in result.stdout


def test_a_run_without_optional_services_needs_explicit_consent():
    result = run(
        HEALTHOPS_TEST_DATABASE_URL="postgresql+psycopg://u:p@localhost/healthops_test",
        HEALTHOPS_EVAL_VERTEX_PROJECT="synthetic-project",
    )
    assert result.returncode == 2
    assert "Not running" in result.stdout
    assert not (Path(__file__).parents[1] / ".local/eval/cases.jsonl").exists()


def test_wrong_database_name_is_refused():
    result = run(
        "--check",
        HEALTHOPS_TEST_DATABASE_URL="postgresql+psycopg://u:p@localhost/healthops",
        HEALTHOPS_EVAL_VERTEX_PROJECT="synthetic-project",
    )
    assert result.returncode == 1
    assert "database healthops_test" in result.stdout


def test_other_backends_need_a_base_url_instead_of_a_vertex_project():
    result = run(
        "--check",
        HEALTHOPS_TEST_DATABASE_URL="postgresql+psycopg://u:p@localhost/healthops_test",
        HEALTHOPS_EVAL_MODEL_BACKEND="ollama",
        HEALTHOPS_EVAL_MODEL_NAME="qwen3:8b",
    )
    assert result.returncode == 1
    assert "model    ollama qwen3:8b" in result.stdout
    assert "missing  HEALTHOPS_EVAL_MODEL_BASE_URL" in result.stdout
    assert "HEALTHOPS_EVAL_VERTEX_PROJECT" not in result.stdout


def test_recorder_separates_final_writer_failure_from_repaired_draft(live_eval):
    from unittest.mock import Mock

    client = Mock()
    response = client.post.return_value
    response.status_code = 200
    for status, final_reason in (("generated", None), ("fallback", "context_budget")):
        response.json.return_value = {
            "answer": "not needed by the recorder",
            "narrative_status": status,
            "narrative_reason": final_reason,
            "narrative_check_reason": "invalid_response_shape",
            "narrative_edit_attempted": True,
            "timing": {"spans": [{"prompt_tokens": 9, "completion_tokens": 2}]},
        }
        live_eval.ask(client, {}, {})
    assert live_eval.prompt_tokens == 18 and live_eval.completion_tokens == 4
    assert [outcome["narrative_reason"] for outcome in live_eval.writer_outcomes] == [
        None,
        "context_budget",
    ]
    assert all("answer" not in outcome for outcome in live_eval.writer_outcomes)


def test_stage_timings_keep_retries_and_failed_turns_but_exclude_free_text(live_eval):
    from unittest.mock import Mock

    client = Mock()
    response = client.post.return_value
    response.status_code = 503
    response.text = "private"
    live_eval.ask(client, {}, {})

    spans = [
        {"stage": "journal_intake", "duration_ms": 120.5, "outcome": "ok"},
        {"stage": "router", "duration_ms": 401, "outcome": "ok"},
        {"stage": "router", "duration_ms": 132, "outcome": "ok"},
        {"stage": "conditional_agent", "duration_ms": 15_001, "outcome": "timeout"},
    ]
    response.status_code = 200
    response.json.return_value = {
        "paired_analysis": {"agent_status": "partial", "series": ["private"]},
        "timing": {
            "request_id": "private",
            "spans": [
                *(s | {"model": "private", "detail": "private"} for s in spans),
                {"stage": "private", "duration_ms": 10, "outcome": "ok"},
                {"stage": "editor", "duration_ms": 10, "outcome": "private"},
                {"stage": "writer", "duration_ms": "private", "outcome": "error"},
            ],
        },
    }
    live_eval.ask(client, {}, {"question": "private"})
    response.json.return_value = {"paired_analysis": {"agent_status": "private"}}
    live_eval.ask(client, {}, {})
    assert len(live_eval.latencies) == 3
    assert live_eval.stage_timings == [
        {"http_status": 503, "agent_status": None, "spans": []},
        {"http_status": 200, "agent_status": "partial", "spans": spans},
        {"http_status": 200, "agent_status": None, "spans": []},
    ]


def test_live_runner_writes_content_free_stage_aggregates(tmp_path, monkeypatch):
    from scripts import eval_live

    # Include an edited input row to check that the export itself enforces the allowlist.
    spans = [
        {"stage": "conditional_model", "duration_ms": 100, "outcome": "ok", "detail": "private"},
        {"stage": "conditional_model", "duration_ms": 300, "outcome": "cancelled"},
        {"stage": "conditional_agent", "duration_ms": 401, "outcome": "timeout"},
        {"stage": "router", "duration_ms": 12, "outcome": "error"},
        {"stage": "private", "duration_ms": 50, "outcome": "ok"},
        {"stage": "writer", "duration_ms": 9, "outcome": "private"},
    ]
    row = {
        "id": "private",
        "passed": False,
        "failure": "private",
        "stage_timings": [
            {"agent_status": "partial", "spans": spans},
            {"agent_status": "private", "spans": []},
        ],
    }
    (tmp_path / "cases.jsonl").write_text(json.dumps(row) + "\n")
    monkeypatch.setenv("HEALTHOPS_TEST_DATABASE_URL", "postgresql://localhost/healthops_test")
    monkeypatch.setattr(eval_live, "check", lambda: ([], []))
    monkeypatch.setattr(eval_live, "revision", lambda: "offline")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--out", str(tmp_path), "-k", "conditional"])
    assert eval_live.main() == 0
    raw = (tmp_path / "stages.json").read_text()
    assert "private" not in raw
    data = json.loads(raw)
    assert data["agent_status"] == {"partial": 1}
    assert set(data["stages"]) == {"conditional_model", "conditional_agent", "router"}
    assert data["stages"]["conditional_model"] == {
        "count": 2,
        "p50_ms": 200,
        "p95_ms": 290,
        "timeout": 0,
        "cancelled": 1,
        "error": 0,
    }
    assert data["stages"]["conditional_agent"]["timeout"] == 1
    assert data["stages"]["router"]["error"] == 1
    assert json.loads((tmp_path / "summary.json").read_text())["passed"] == 0
