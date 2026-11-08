"""A personal pilot cannot accidentally publish the synthetic service or reuse its identity."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[2] / "src/deployment/cloud-run"
sys.path.insert(0, str(FOLDER))
spec = importlib.util.spec_from_file_location(
    "personal_deploy", FOLDER / "deploy_personal.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def config():
    c = json.loads((FOLDER / "config.example.json").read_text())
    return c | {
        "service": "healthops-personal-api",
        "database_secret": "healthops-personal-database-url",
        "service_account": f"healthops-personal-run@{c['project']}.iam.gserviceaccount.com",
    }


def test_personal_pilot_retains_application_auth_and_disables_test_dates():
    command = module.command(config())
    assert "--allow-unauthenticated" in command
    assert "--max=1" in command
    assert any("HEALTHOPS_DATA_MODE=personal" in arg for arg in command)
    assert any(
        "HEALTHOPS_ASSISTANT_ALLOW_TODAY_OVERRIDE=false" in arg for arg in command
    )
    assert any(
        "HEALTHOPS_DATABASE_URL=healthops-personal-database-url:" in arg
        for arg in command
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("service", "healthops-ms3-api"),
        ("database_secret", "healthops-ms3-database-url"),
        ("service_account", "shared@example.test"),
    ],
)
def test_reject_shared_resources(key, value):
    with pytest.raises(ValueError):
        module.command(config() | {key: value})
