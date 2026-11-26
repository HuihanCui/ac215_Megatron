"""System test: one user's journey through the public surface, over HTTP, on real PostgreSQL.

The journey follows the product flow: an operator creates the account with the real CLI
function, the iOS app uploads (the committed app payload sample, then six weeks of committed
synthetic history), the Overview tab reads history and the deterministic tools, the Ask tab
gets a verified answer and a cross-device estimate with its red-flag warning, and finally the
operator revokes the token. Every component is the real one except the LLM, which is scripted
because CI has no model server: the router, tool execution, claim verification and cards run
unchanged. No wearable data here belongs to a person.

Select with `pytest -m system`; it also carries the integration marker because it needs the
database. The step comments are the user-facing checkpoints a demo walks through.
"""

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fixture_checkpoint import write_checkpoint
from test_assistant import call
from test_assistant_api import NY, router_call, summary_call
from test_assistant_routing import decision

from healthops.assistant.model import ModelTurn, ScriptedChatModel
from healthops.cli import create_user
from healthops.cli import main as cli_main
from healthops.config import Settings
from healthops.main import create_app

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import synthetic_history  # noqa: E402  (committed evaluation history; no real person's data)

pytestmark = [pytest.mark.integration, pytest.mark.system]

TODAY = synthetic_history.TODAY.isoformat()  # 2026-10-02
WEEK = "2026-09-26 to 2026-10-02"


def scripted_turns():
    """Two questions: a weekly resting-heart-rate summary, then a cross-device steps estimate."""
    return [
        # Question 1: router -> daily_summary -> structured findings (verified against the card).
        router_call("resting_heart_rate", WEEK),
        ModelTurn(
            tool_calls=[
                summary_call(
                    metric="resting_heart_rate",
                    timezone=NY,
                    start_date="2026-09-26",
                    end_date="2026-10-02",
                )
            ]
        ),
        ModelTurn(
            tool_calls=[
                call(
                    "state_findings",
                    findings=[
                        "value_on_date e1.healthkit 2026-09-30",
                        "window_summary e1.healthkit",
                    ],
                )
            ]
        ),
        # Question 2: router -> reconcile_devices -> finding on the reconciliation card.
        decision(
            intent="device_reconciliation", metrics=["steps"], window={"phrase": "2026-09-30"}
        ),
        ModelTurn(tool_calls=[call("reconcile_devices", metric="steps", date="2026-09-30")]),
        ModelTurn(tool_calls=[call("state_findings", findings=["value_on_date e1 2026-09-30"])]),
    ]


def test_user_journey_from_onboarding_to_verified_answers(
    migrated_database, engine, tmp_path, monkeypatch
):
    pytest.importorskip("torch")
    write_checkpoint(tmp_path / "model")
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        reconcile_model_dir=str(tmp_path / "model"),
        assistant_allow_today_override=True,
    )
    app = create_app(settings, chat_model=ScriptedChatModel(scripted_turns()))
    with TestClient(app) as client:
        # 1. Operator onboarding: the real CLI function writes a 0600 credentials file.
        from sqlalchemy.orm import Session

        credentials_file = tmp_path / "credentials.json"
        with Session(engine) as session:
            create_user(session, "synthetic-journey", credentials_file, days=45)
            session.commit()
        assert credentials_file.stat().st_mode & 0o777 == 0o600
        credentials = json.loads(credentials_file.read_text())
        auth = {"Authorization": f"Bearer {credentials['token']}"}
        # The app declares what kind of data it uploads; a synthetic environment refuses an
        # upload without that declaration (the boundary test covers every mode/kind pair).
        headers = auth | {"X-HealthOps-Data-Kind": "synthetic"}
        assert client.get("/v1/me").status_code == 401
        me = client.get("/v1/me", headers=headers)
        assert me.status_code == 200, me.text
        assert me.json()["display_name"] == "synthetic-journey"
        assert me.json()["data_mode"] == "synthetic"

        # 2. The app uploads: the committed iOS payload sample, replay-safe.
        app_payload = json.loads((ROOT / "examples/ios-upload.synthetic.json").read_text())
        undeclared = client.post("/v1/observations/batch", headers=auth, json=app_payload)
        assert undeclared.status_code == 403, undeclared.text
        first = client.post("/v1/observations/batch", headers=headers, json=app_payload)
        assert first.status_code == 200, first.text
        assert first.json() == {"received": 7, "inserted": 7, "duplicates": 0}
        again = client.post("/v1/observations/batch", headers=headers, json=app_payload)
        assert again.json() == {"received": 7, "inserted": 0, "duplicates": 7}

        # 3. Six weeks of committed synthetic history, one batch (under the 500-record limit).
        history = synthetic_history.observations()
        assert len(history) <= 500
        bulk = client.post(
            "/v1/observations/batch", headers=headers, json={"observations": history}
        )
        assert bulk.status_code == 200, bulk.text
        assert bulk.json() == {"received": len(history), "inserted": len(history), "duplicates": 0}

        # 4. Overview: the history pages through, and the tools see exactly what was uploaded.
        items, offset = [], 0
        while offset is not None:
            page = client.get(
                "/v1/observations", params={"limit": 200, "offset": offset}, headers=headers
            ).json()
            items.extend(page["items"])
            offset = page["next_offset"]
        assert len(items) == 7 + len(history)
        availability = client.get(
            "/v1/tools/availability",
            params={"timezone": NY, "start_date": "2026-08-21", "end_date": TODAY},
            headers=headers,
        )
        assert availability.status_code == 200, availability.text
        series = {(s["provider"], s["metric"]): s for s in availability.json()["series"]}
        days_with_steps = len({r["started_at"][:10] for r in history if r["metric"] == "steps"})
        assert series[("google_health", "steps")]["local_days_with_records"] == days_with_steps
        assert ("healthkit", "resting_heart_rate") in series
        steps = client.get(
            "/v1/tools/daily-summary",
            params={
                "metric": "steps",
                "timezone": NY,
                "start_date": "2026-09-26",
                "end_date": TODAY,
            },
            headers=headers,
        ).json()
        # The iOS sample touches 2026-10-01 (a 420-step interval, a 55.5 bpm resting sample), so
        # day-level checks use 2026-09-30, which only the six-week history covers.
        google = next(p for p in steps["providers"] if p["provider"] == "google_health")
        by_day = {d["date"]: d for d in google["days"]}
        # A zero-step day is a measurement, not missing data (decimal text, six places).
        assert Decimal(by_day["2026-09-29"]["daily_total"]) == 0
        rhr = client.get(
            "/v1/tools/daily-summary",
            params={
                "metric": "resting_heart_rate",
                "timezone": NY,
                "start_date": "2026-09-26",
                "end_date": TODAY,
            },
            headers=headers,
        ).json()
        apple = next(p for p in rhr["providers"] if p["provider"] == "healthkit")
        rhr_days = {d["date"]: d for d in apple["days"]}
        assert rhr_days["2026-09-30"]["sample_mean"] == "54.000000"

        # 5. Ask: a weekly summary question answered with a verified explanation.
        asked = client.post(
            "/v1/assistant/ask",
            headers=headers,
            json={
                "question": f"How was my resting heart rate from {WEEK}?",
                "timezone": NY,
                "today": TODAY,
            },
        )
        assert asked.status_code == 200, asked.text
        answer = asked.json()
        assert answer["status"] == "answered", answer
        assert answer["explanation_status"] == "verified"
        assert answer["completion_status"] == "complete"
        assert all(c["valid"] for c in answer["claims"]) and len(answer["claims"]) == 2
        card = next(c for c in answer["cards"] if c["evidence_id"] == "e1.healthkit")
        row = next(r for r in card["rows"] if r["date"] == "2026-09-30")
        assert row["display"].startswith("54")
        assert "2026-09-30" in answer["answer"] and "54" in answer["answer"]

        # 6. Ask: a cross-device estimate on a day where only Fitbit has steps -> red flag shown.
        reconciled = client.post(
            "/v1/assistant/ask",
            headers=headers,
            json={
                "question": "Which device is closer on my steps on 2026-09-30?",
                "timezone": NY,
                "today": TODAY,
            },
        )
        assert reconciled.status_code == 200, reconciled.text
        estimate = reconciled.json()
        assert estimate["status"] == "answered" and estimate["explanation_status"] == "verified"
        card = next(c for c in estimate["cards"] if c["kind"] == "reconciliation")
        assert card["reconciliation"]["q50"] is not None
        assert card["reconciliation"]["attribution"] is None
        assert "single_device" in card["warnings"]
        assert "Data may not be sufficient; the result may not be reliable." in estimate["answer"]

        # 7. Operator offboarding: revoke the token with the real CLI; the app is locked out.
        monkeypatch.setenv("HEALTHOPS_DATABASE_URL", migrated_database)
        monkeypatch.setenv("HEALTHOPS_ENVIRONMENT", "local")
        monkeypatch.setattr(
            sys, "argv", ["healthops", "revoke-token", "--token-id", credentials["token_id"]]
        )
        cli_main()
        assert client.get("/v1/me", headers=headers).status_code == 401
        assert client.get("/health/ready").status_code == 200
