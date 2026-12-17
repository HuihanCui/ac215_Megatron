"""The live evaluation runner refuses to start, and calls nothing, without its settings."""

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
