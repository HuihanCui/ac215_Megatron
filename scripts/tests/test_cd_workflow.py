"""Static checks of the CD workflow: the live evaluation gate must precede every deployment."""

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
ROOT = Path(__file__).parents[2]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/cd.yml").read_text())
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


def test_released_api_image_serves_the_reconciliation_model_the_gate_evaluated():
    # The gate fetches the pinned artifacts (healthops/demo-artifacts.json) and evaluates with
    # them; the released image must bundle the same ones, or device comparisons are refused.
    gate = JOBS["eval-gate"]["steps"]
    fetch = next(s["run"] for s in gate if "healthops.demo_artifacts" in s.get("run", ""))
    assert "HEALTHOPS_DEMO_RECONCILIATION_ONLY=true" in fetch
    evaluate = next(s for s in gate if "scripts/eval_live.py" in s.get("run", ""))
    assert evaluate["env"]["HEALTHOPS_RECONCILE_MODEL_DIR"].endswith("/artifacts/reconciliation")

    api = next(s for s in JOBS["images"]["steps"] if s.get("id") == "api")
    args = dict(line.split("=", 1) for line in api["with"]["build-args"].split())
    assert args["INSTALL_RECONCILE"] == "true"
    assert args["BUNDLE_DEMO_RECONCILIATION"] == "true"  # Dockerfile installs under /app/models

    # The same image arguments as the local Vertex demo, which serves the model.
    class ComposeLoader(yaml.SafeLoader):
        """Compose's merge tags (!reset, !override) do not affect build arguments."""

    ComposeLoader.add_multi_constructor("!", lambda loader, suffix, node: None)
    demo = yaml.load((ROOT / "compose.web-demo-vertex.yml").read_text(), Loader=ComposeLoader)
    assert (
        args["RECONCILE_MODEL_DIR"]
        == demo["services"]["demo-api"]["build"]["args"]["RECONCILE_MODEL_DIR"]
    )


def test_gate_database_is_the_isolated_test_database():
    service = JOBS["eval-gate"]["services"]["postgres"]
    assert service["env"]["POSTGRES_DB"] == "healthops_test"
    assert JOBS["eval-gate"]["env"]["HEALTHOPS_TEST_DATABASE_URL"].endswith("/healthops_test")
