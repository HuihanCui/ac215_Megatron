"""Live, opt-in API journeys on isolated synthetic PostgreSQL accounts."""

import json
import os
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from healthops.config import Settings
from healthops.main import create_app

BANK = Path(__file__).parents[1] / "eval/assistant_multilingual_journeys.synthetic.jsonl"
CASES = [json.loads(line) for line in BANK.read_text().splitlines()]


def test_journey_bank():
    assert {case["language"] for case in CASES} == {"en", "zh", "es", "fr", "it"}
    assert len({case["id"] for case in CASES}) == len(CASES)
    questions = [turn["question"] for case in CASES for turn in case["turns"]]
    assert len(questions) == len(set(questions))
    operations = {turn["op"] for case in CASES for turn in case["turns"]}
    assert operations == {"save", "read", "undo", "correct", "no_write", "daily_summary"}


def check_entries(actual, expected):
    assert len(actual) == len(expected)
    remaining = actual.copy()
    for target in expected:
        (match,) = [
            row
            for row in remaining
            if target["text"].casefold() in row["note"].casefold()
            and row["day"] == target["day"]
            and row["kind"] == target["kind"]
        ]
        assert match["activity"] == target["activity"]
        assert set(match["regions"]) == set(target["regions"])
        assert match.get("duration_text") == target["duration_text"]
        remaining.remove(match)


@pytest.mark.skipif(not os.getenv("HEALTHOPS_EVAL_VERTEX_PROJECT"), reason="Live Vertex opt-in")
@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_live_journey(case, migrated_database, credentials, record, engine, live_eval):
    live_eval.case(case["id"], "multilingual_journeys")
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
    receipt = None
    with TestClient(create_app(settings)) as client:
        owner = client.get("/v1/me", headers=headers).json()["id"]

        def rows():
            with engine.connect() as db:
                days = db.scalars(
                    text("SELECT DISTINCT day FROM journal_events WHERE user_id=:id"), {"id": owner}
                ).all()
            result = []
            for day in days:
                response = client.get(
                    "/v1/journal/events", params={"day": str(day)}, headers=headers
                )
                response.raise_for_status()
                result.extend(response.json())
            return sorted(result, key=lambda row: row["id"])

        for turn in case["turns"]:
            op = turn["op"]
            before = rows()
            args = dict(
                question=turn["question"],
                today="2026-12-02",
                timezone="America/New_York",
                message_id=str(uuid4()),
            )
            if op in {"correct", "undo"}:
                assert receipt
                args["journal_receipt"] = receipt
            if op == "daily_summary":
                at = turn["day"] + "T12:00:00-05:00"
                obs = record | dict(
                    started_at=at, ended_at=at, metric=turn["metric"], value=turn["value"]
                )
                client.post(
                    "/v1/observations/batch", headers=headers, json={"observations": [obs]}
                ).raise_for_status()
            response = live_eval.ask(client, headers, args)
            response.raise_for_status()
            answer = response.json()
            after = rows()
            assert any(s["stage"] == "journal_intake" for s in answer["timing"]["spans"])
            if op == "no_write":
                assert answer["status"] in {
                    "answered",
                    "refused",
                    "needs_clarification",
                    "insufficient_data",
                }
            else:
                assert answer["status"] == "answered", answer["answer"]
            if op in {"save", "correct"}:
                check_entries(after, turn["entries"])
                assert {r["id"] for r in answer["journal_evidence"]} == {r["id"] for r in after}
                if op == "correct":
                    assert (
                        receipt == answer["journal_receipt"] and after[0]["id"] == before[0]["id"]
                    )
                receipt = answer["journal_receipt"]
                assert receipt
            elif op == "undo":
                assert before and not after and not answer.get("journal_receipt")
            else:
                assert after == before and not answer.get("journal_receipt")
                if op == "read":
                    matches = [
                        r for r in before if r["day"] == turn["day"] and r["kind"] == turn["kind"]
                    ]
                    assert answer["journal_evidence"] == matches
                    assert turn["day"] in answer["answer"]
                if op == "daily_summary":
                    spec = answer["request_spec"]
                    assert spec is not None, answer["answer"]
                    assert spec["language"] == case["language"]
                    assert spec["window"] == {"start_date": turn["day"], "end_date": turn["day"]}
                    assert any(
                        t["name"] == op and t["status"] == "ok" for t in answer["tool_calls"]
                    )
                    assert any(
                        c["metric"] == turn["metric"]
                        and any(
                            r["date"] == turn["day"]
                            and r["value"] is not None
                            and Decimal(r["value"]) == turn["value"]
                            for r in c["rows"]
                        )
                        for c in answer["cards"]
                    )
