"""Browser-CI API: real HTTP/auth/tools/PostgreSQL, a scripted LLM, synthetic history only.

Run from api-service: uv run python tests/serve_web_fixture.py
This entry point is never used by make web-demo or a production command.
"""

import json
import os
from datetime import date
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from test_assistant import call
from test_assistant_routing import decision

from healthops.assistant.model import ModelTurn, ScriptedChatModel
from healthops.cli import create_user
from healthops.config import Settings
from healthops.db import build_engine
from healthops.main import create_app
from healthops.web_demo import ZONE, ensure_manifest, observations


def build_fixture():
    database = os.environ["HEALTHOPS_TEST_DATABASE_URL"]
    if make_url(database).database != "healthops_test":
        raise ValueError("Browser tests require the dedicated healthops_test database.")
    os.environ["HEALTHOPS_DATABASE_URL"] = database
    command.upgrade(Config("alembic.ini"), "head")
    folder = Path(os.getenv("HEALTHOPS_WEB_TEST_STATE", ".local/browser-tests"))
    folder.mkdir(parents=True, exist_ok=True)
    credential = folder / "credentials.json"
    credential.unlink(missing_ok=True)
    engine = build_engine(database)
    try:
        with Session(engine) as session:
            create_user(session, "Synthetic browser test", credential, days=1)
    finally:
        engine.dispose()
    ensure_manifest(folder, date(2026, 11, 24), rolling=False)

    def answer_turns():
        return [
            decision(metrics=["steps"], window={"phrase": "2026-11-18 to 2026-11-24"}),
            ModelTurn(
                tool_calls=[
                    call(
                        "daily_summary",
                        metric="steps",
                        timezone=ZONE,
                        start_date="2026-11-18",
                        end_date="2026-11-24",
                    )
                ]
            ),
            ModelTurn(
                tool_calls=[call("state_findings", findings=["window_summary e1.google_health"])]
            ),
        ]

    steps = ScriptedChatModel(answer_turns() + [decision("needs_clarification")] + answer_turns())
    hrv = ScriptedChatModel(
        [
            decision(
                intent="comparison",
                metrics=["hrv_rmssd"],
                window={"phrase": "2026-11-18 to 2026-11-24"},
                baseline={"phrase": "2026-11-11 to 2026-11-17"},
            ),
            ModelTurn(
                tool_calls=[
                    call(
                        "period_comparison",
                        metric="hrv_rmssd",
                        timezone=ZONE,
                        baseline_start="2026-11-11",
                        baseline_end="2026-11-17",
                        current_start="2026-11-18",
                        current_end="2026-11-24",
                    )
                ]
            ),
            ModelTurn(
                tool_calls=[call("state_findings", findings=["window_difference e1.google_health"])]
            ),
        ]
    )

    class BrowserModel:
        """Keep the two scripted conversations independent of pytest collection order."""

        info = steps.info

        async def complete(self, messages, tools, *, require_tool=False):
            is_hrv = any(m["role"] == "user" and "RMSSD" in m["content"] for m in messages)
            model = hrv if is_hrv else steps
            return await model.complete(messages, tools, require_tool=require_tool)

    app = create_app(
        Settings(database_url=database, data_mode="synthetic"), chat_model=BrowserModel()
    )
    token = json.loads(credential.read_text())["token"]
    with TestClient(app) as client:
        # Give the UI fixed, distinguishable zero and missing values on the seven-day chart.
        rows = observations(date(2026, 11, 24))
        zero = {}
        chart = []
        for row in rows:
            day = row["started_at"][:10]
            if row["metric"] == "steps":
                if day == "2026-11-21" or (day == "2026-11-19" and row["provider"] == "healthkit"):
                    continue
                if day == "2026-11-22":
                    zero[row["provider"]] = row
                    continue
            chart.append(row)
        for row in zero.values():
            chart.append(
                row
                | {
                    "value": 0,
                    "aggregation": "daily_total",
                    "started_at": "2026-11-22T00:00:00-05:00",
                    "ended_at": "2026-11-23T00:00:00-05:00",
                }
            )
        for offset in range(0, len(chart), 500):
            result = client.post(
                "/v1/observations/batch",
                headers={"Authorization": f"Bearer {token}", "X-HealthOps-Data-Kind": "synthetic"},
                json={"observations": chart[offset : offset + 500]},
            )
            result.raise_for_status()
    return app


if __name__ == "__main__":
    uvicorn.run(build_fixture(), host="127.0.0.1", port=8002, access_log=False)
