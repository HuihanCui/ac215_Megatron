"""Static checks of the CD workflow: the live evaluation gate must precede every deployment."""

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
WORKFLOW = yaml.safe_load((Path(__file__).parents[2] / ".github/workflows/cd.yml").read_text())
JOBS = WORKFLOW["jobs"]


def test_deploy_waits_for_the_gate_and_the_images():
    assert set(JOBS["deploy"]["needs"]) == {"images", "eval-gate"}


def test_gate_runs_under_the_same_admission_rule_as_the_build():
    assert JOBS["eval-gate"]["if"] == JOBS["images"]["if"]
    assert "vars.MS5_CD_ENABLED == 'true'" in JOBS["eval-gate"]["if"]
    assert JOBS["eval-gate"]["environment"] == "ms5"


def test_gate_uses_its_own_identity_and_the_committed_decision_rule():
    steps = JOBS["eval-gate"]["steps"]
    auth = next(s for s in steps if s.get("uses", "").startswith("google-github-actions/auth"))
    assert auth["with"]["service_account"] == "${{ vars.MS5_EVAL_SERVICE_ACCOUNT }}"
    runs = [s.get("run", "") for s in steps]
    assert any("scripts/eval_live.py" in r for r in runs)
    gate = next(r for r in runs if "eval/gate.py" in r)
    assert "--policy" not in gate  # the committed gate-policy.json decides
    upload = next(s for s in steps if s.get("uses", "").startswith("actions/upload-artifact"))
    assert "cases.jsonl" not in upload["with"]["path"]  # aggregates only


def test_gate_database_is_the_isolated_test_database():
    service = JOBS["eval-gate"]["services"]["postgres"]
    assert service["env"]["POSTGRES_DB"] == "healthops_test"
    assert JOBS["eval-gate"]["env"]["HEALTHOPS_TEST_DATABASE_URL"].endswith("/healthops_test")
