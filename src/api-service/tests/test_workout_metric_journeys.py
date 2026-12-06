import json
import os
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from healthops.config import Settings
from healthops.main import create_app
from healthops.schemas import UNITS, Metric

CASES = [
    json.loads(line)
    for line in (Path(__file__).parents[1] / "eval/workout_metric.synthetic.jsonl")
    .read_text()
    .splitlines()
]


@pytest.mark.skipif(not os.getenv("HEALTHOPS_EVAL_VERTEX_PROJECT"), reason="Live Vertex opt-in")
@pytest.mark.parametrize("case", CASES, ids=[c["ask"] for c in CASES])
def test_workout_metric(case, migrated_database, credentials, record, live_eval):
    live_eval.case(f"workout_metric-{CASES.index(case) + 1:02d}", "workout_metric")
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        assistant_model_backend="vertex",
        vertex_project=os.environ["HEALTHOPS_EVAL_VERTEX_PROJECT"],
        assistant_model_name="google/gemini-3.5-flash-lite",
        assistant_allow_today_override=True,
    )
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    with TestClient(create_app(settings)) as client:

        def ask(question):
            response = live_eval.ask(
                client,
                headers,
                dict(
                    question=question, timezone="UTC", today="2026-12-03", message_id=str(uuid4())
                ),
            )
            response.raise_for_status()
            return response.json()

        saved = ask(case["log"])
        assert saved.get("journal_receipt"), saved
        metric = Metric(case["metric"])
        day = date(2026, 11, 28) + timedelta(days=case["offset"])
        total = metric in {Metric.SLEEP_DURATION, Metric.STEPS}
        observed = 21600 if metric == Metric.SLEEP_DURATION else 63
        for d, value in [
            (day, observed),
            (date(2026, 11, 20), observed + 10),
            (date(2026, 11, 26), observed + 99),
        ]:
            at = f"{d}T00:00:00Z"
            row = record | dict(
                source_record_id=str(uuid4()),
                metric=metric.value,
                unit=UNITS[metric],
                value=value,
                aggregation="daily_total" if total else "sample",
                started_at=at,
                ended_at=f"{d + timedelta(days=1)}T00:00:00Z" if total else at,
                source_timezone="UTC",
            )
            client.post(
                "/v1/observations/batch", headers=headers, json={"observations": [row]}
            ).raise_for_status()
        result = ask(case["ask"])
        assert result["status"] == "answered", result["answer"]
        evidence = result["workout_metric"]
        assert evidence["training_dates"] == ["2026-11-28"]
        (point,) = evidence["comparisons"]
        assert point["day"] == str(day)
        assert point.get("seconds", point.get("value")) == observed
        assert point.get("baseline_seconds", point.get("baseline_mean")) == observed + 10
        assert not result.get("journal_receipt")


def test_selected_dates_and_missing_values(migrated_database, credentials, record):
    from healthops.assistant.model import ModelTurn, ScriptedChatModel, ToolCallRequest

    question = "How many steps on back days last week?"
    args = dict(
        language="en",
        date_text="last week",
        workout_text="back days",
        metric_text="steps",
        metric="steps",
        activity="back_training",
        day_offset=0,
        later_bedtime_text="",
    )
    turn = ModelTurn(tool_calls=[ToolCallRequest("query", "read_workout_metric", json.dumps(args))])
    app = create_app(
        Settings(
            database_url=migrated_database,
            environment="local",
            assistant_model_backend="vertex",
            assistant_allow_today_override=True,
        ),
        chat_model=ScriptedChatModel([turn, turn]),
    )
    with TestClient(app) as client:
        alice, bob = credentials
        for who, date_num, kind, activity, note in [
            (alice, 24, "workout", "back_training", "trained back"),
            (alice, 24, "workout", "row", "cable rows"),
            (alice, 26, "workout", "bench_press", "bench"),
            (alice, 27, "workout", "lat_pulldown", "pulldowns"),
            (alice, 28, "meal", "unknown", "baby back ribs"),
            (bob, 25, "workout", "back_training", "back day"),
        ]:
            client.post(
                "/v1/journal/events",
                headers=who,
                json=dict(
                    id=str(uuid4()),
                    day=f"2026-11-{date_num}",
                    kind=kind,
                    activity=activity,
                    note=note,
                ),
            ).raise_for_status()
        for n in (24, 25, 26, 28):
            obs = record | dict(
                metric="steps",
                unit="count",
                value=0 if n == 24 else 999,
                source_record_id=str(uuid4()),
                aggregation="daily_total",
                started_at=f"2026-11-{n}T00:00:00Z",
                ended_at=f"2026-11-{n + 1}T00:00:00Z",
            )
            client.post(
                "/v1/observations/batch", headers=alice, json={"observations": [obs]}
            ).raise_for_status()
        for who, days in [(alice, ["2026-11-24", "2026-11-27"]), (bob, ["2026-11-25"])]:
            resp = client.post(
                "/v1/assistant/ask",
                headers=who,
                json=dict(question=question, timezone="UTC", today="2026-12-03"),
            )
            resp.raise_for_status()
            evidence = resp.json()["workout_metric"]
            assert evidence["training_dates"] == days
            if who == alice:
                (point,) = evidence["comparisons"]
                assert point["value"] == 0 and point["day"] == days[0] and point["baseline_n"] == 0
                assert "2026-11-27" in resp.json()["answer"]
            else:
                assert not evidence["comparisons"] and resp.json()["status"] == "insufficient_data"
