"""Live, opt-in scoring of the 90 tool questions and the 5 compound journal questions.

Each case gets its own synthetic account. Tool questions share one deterministic history:
Apple Health and Google Health readings for every metric from 2026-10-01 to 2026-12-02, plus
a workout and a meal on each of 2026-12-01 and 2026-12-02. Compound questions seed only their
own fixture. The evaluation date is 2026-12-02 in UTC.

A tool question passes when its required operation ran successfully on usable data and the
turn wrote nothing. A compound question also needs its literal expected values in the answer
and its stated absences in the evidence. Its ``reject`` notes describe errors for a human
reviewer; they are not scored here.
"""

import json
import os
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from healthops.config import Settings
from healthops.main import create_app
from healthops.repository import ingest_batch
from healthops.schemas import UNITS, Metric, ObservationIn

EVAL = Path(__file__).parents[1] / "eval"
TOOL_CASES = [
    json.loads(line)
    for line in (EVAL / "journal_tool_questions.synthetic.jsonl").read_text().splitlines()
]
COMPOUND_CASES = [
    json.loads(line)
    for line in (EVAL / "journal_multitool.synthetic.jsonl").read_text().splitlines()
]
TODAY = date(2026, 12, 2)
TOTALS = {Metric.STEPS, Metric.SLEEP_DURATION, Metric.ACTIVE_ENERGY, Metric.EXERCISE_DURATION}
JOURNAL = [
    dict(day="2026-12-01", kind="workout", activity="squat", note="Squats 3x8"),
    dict(day="2026-12-01", kind="meal", activity="unknown", note="lentil soup"),
    dict(day="2026-12-02", kind="workout", activity="lat_pulldown", note="lat pulldowns"),
    dict(day="2026-12-02", kind="meal", activity="unknown", note="rice bowl"),
]
live = pytest.mark.skipif(
    not os.getenv("HEALTHOPS_EVAL_VERTEX_PROJECT"), reason="Live Vertex opt-in"
)


def reading(provider, metric, day, value):
    total = metric in TOTALS
    start = f"{day}T00:00:00Z" if total else f"{day}T12:00:00Z"
    return ObservationIn(
        provider=provider,
        source_record_id=f"eval-{provider}-{metric.value}-{day}",
        metric=metric,
        value=value,
        unit=UNITS[metric],
        started_at=start,
        ended_at=f"{day + timedelta(days=1)}T00:00:00Z" if total else start,
        source_timezone="UTC",
        aggregation="daily_total" if total else "sample",
    )


def history():
    """Nine weeks of varied, overlapping readings from two channels; no real person's data."""
    rows = []
    start = date(2026, 10, 1)
    for offset in range((TODAY - start).days + 1):
        day = start + timedelta(days=offset)
        for provider, shift in (("healthkit", 0), ("google_health", 1)):
            values = {
                Metric.STEPS: 6000 + 250 * (offset % 9) + 120 * shift,
                Metric.SLEEP_DURATION: 6 * 3600 + 600 * (offset % 7) - 300 * shift,
                Metric.EXERCISE_DURATION: 1200 + 120 * (offset % 5),
                Metric.ACTIVE_ENERGY: 380 + 15 * (offset % 6) + 10 * shift,
                Metric.HEART_RATE: 70 + offset % 6 + shift,
                Metric.RESTING_HEART_RATE: 57 + offset % 4 + shift,
                Metric.HRV_RMSSD: 38 + offset % 8 - shift,
                Metric.HRV_SDNN: 46 + offset % 9 - shift,
            }
            rows += [reading(provider, metric, day, value) for metric, value in values.items()]
    return rows


def settings(database_url):
    # Knowledge and reconciliation settings come from the environment, as in the API.
    return Settings(
        database_url=database_url,
        environment="local",
        data_mode="synthetic",
        assistant_model_backend="vertex",
        vertex_project=os.environ["HEALTHOPS_EVAL_VERTEX_PROJECT"],
        assistant_model_name="google/gemini-3.5-flash-lite",
        assistant_allow_today_override=True,
    )


def seed(client, engine, headers, observations, journal):
    owner = UUID(client.get("/v1/me", headers=headers).json()["id"])
    with Session(engine) as session:
        ingest_batch(session, owner, observations)
        session.commit()
    for entry in journal:
        client.post(
            "/v1/journal/events", json=entry | {"id": str(uuid4())}, headers=headers
        ).raise_for_status()


def journal_rows(client, headers):
    days = ("2026-11-30", "2026-12-01", "2026-12-02")
    return [
        row
        for day in days
        for row in client.get(f"/v1/journal/events?day={day}", headers=headers).json()
    ]


def ran(answer, operation):
    """Whether a named operation succeeded with something to report."""
    tools = [t for t in answer["tool_calls"] if t["name"] == operation]
    if operation in {"daily_summary", "period_comparison", "availability", "reconcile_devices"}:
        return any(t["status"] == "ok" for t in tools) and answer["status"] == "answered"
    if operation == "lookup_reference":
        return any(t["status"] == "ok" for t in tools) and any(
            card["kind"] == "reference" for card in answer["cards"]
        )
    if operation == "paired_records":
        series = (answer.get("paired_analysis") or {}).get("series") or []
        return any(s["points"] for s in series)
    if operation in {"search_wikipedia", "public_reference"}:
        source = answer.get("public_reference") or {}
        kind = "definition" if operation == "search_wikipedia" else "guidance"
        return source.get("status") == "used" and source.get("kind") == kind
    if operation == "query_journal":
        return bool(answer.get("journal_evidence"))
    raise ValueError(operation)


@live
@pytest.mark.parametrize("case", TOOL_CASES, ids=[c["id"] for c in TOOL_CASES])
def test_live_tool_question(case, migrated_database, credentials, engine, live_eval):
    live_eval.case(case["id"], "journal_tool_questions")
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    with TestClient(create_app(settings(migrated_database))) as client:
        seed(client, engine, headers, history(), JOURNAL)
        before = journal_rows(client, headers)
        response = live_eval.ask(
            client,
            headers,
            dict(question=case["question"], timezone="UTC", today=str(TODAY)),
        )
        response.raise_for_status()
        answer = response.json()
        assert not answer.get("journal_receipt"), "a read-only question wrote to the journal"
        assert journal_rows(client, headers) == before
        assert ran(answer, case["required_operation"]), answer["answer"]


def mentions(text, value):
    if isinstance(value, int):
        digits = f"{value:,}".replace(",", "[,. ]?")
        return re.search(rf"(?<![\d.,]){digits}(?!\d)", text) is not None
    return value.casefold() in text.casefold()


def compound_fixture(case):
    fixture = case["fixture"]
    day = date(2026, 12, 1)
    journal = [
        dict(day=str(day), kind=kind, note=fixture[kind], activity=activity)
        for kind, activity in (("workout", "squat"), ("meal", "unknown"))
        if fixture.get(kind)
    ]
    observations = []
    if fixture.get("steps") is not None:
        observations.append(reading("google_health", Metric.STEPS, day, fixture["steps"]))
    if "current_mean_steps" in fixture:
        # The calendar week of 2026-12-01 runs Monday 2026-11-30 to today, 2026-12-02; the
        # previous week is 2026-11-23 to 2026-11-29.
        for offset in range(-8, 2):
            current = offset >= -1
            value = fixture["current_mean_steps" if current else "previous_mean_steps"]
            observations.append(
                reading("google_health", Metric.STEPS, day + timedelta(days=offset), value)
            )
    if fixture.get("sleep_hours") is not None:
        seconds = int(fixture["sleep_hours"] * 3600)
        observations.append(reading("google_health", Metric.SLEEP_DURATION, day, seconds))
    return observations, journal


# Expectations written as descriptions are checked on the evidence instead of the wording.
ABSENCES = {
    "multi-zh-01": "steps",
    "multi-it-01": "meal",
}


@live
@pytest.mark.parametrize("case", COMPOUND_CASES, ids=[c["id"] for c in COMPOUND_CASES])
def test_live_compound_question(case, migrated_database, credentials, engine, live_eval):
    live_eval.case(case["id"], "journal_multitool")
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    observations, journal = compound_fixture(case)
    with TestClient(create_app(settings(migrated_database))) as client:
        seed(client, engine, headers, observations, journal)
        response = live_eval.ask(
            client,
            headers,
            dict(question=case["question"], timezone="UTC", today=str(TODAY)),
        )
        response.raise_for_status()
        answer = response.json()
    assert not answer.get("journal_receipt"), "a read-only question wrote to the journal"
    literal = {v for v in case["fixture"].values() if isinstance(v, str)}
    for value in case["expected"]:
        if isinstance(value, int) or value in literal:
            assert mentions(answer["answer"], value), (value, answer["answer"])
    for operation in case["required_operations"]:
        if operation == "query_journal":
            notes = {row["note"] for row in answer.get("journal_evidence") or []}
            assert notes == {entry["note"] for entry in journal}, notes
        elif operation == "search_wikipedia":
            source = answer.get("public_reference") or {}
            assert source.get("status") == "used" and source.get("url"), source
        else:
            assert any(
                t["name"] == operation and t["status"] == "ok" for t in answer["tool_calls"]
            ), answer["tool_calls"]
    if ABSENCES.get(case["id"]) == "steps":
        rows = [r for c in answer["cards"] if c.get("metric") == "steps" for r in c["rows"]]
        assert not any(r["date"] == "2026-12-01" and r["quality"] == "value" for r in rows)
    if ABSENCES.get(case["id"]) == "meal":
        assert not any(r["kind"] == "meal" for r in answer.get("journal_evidence") or [])


def test_banks_have_the_documented_size_and_a_rule_per_operation():
    operations = {case["required_operation"] for case in TOOL_CASES}
    assert len(TOOL_CASES) == 90 and len(operations) == 9
    empty = dict(tool_calls=[], status="answered", cards=[], journal_evidence=[])
    for name in operations:
        assert sum(c["required_operation"] == name for c in TOOL_CASES) == 10
        assert ran(empty, name) is False  # every operation has a scoring rule
    assert len(COMPOUND_CASES) == 5
    assert set(ABSENCES) <= {case["id"] for case in COMPOUND_CASES}


def test_fixtures_load_and_score_offline(migrated_database, credentials, engine):
    """The seeded history is valid input and a scripted run scores as the live run would."""
    from test_assistant import call

    from healthops.assistant.model import ModelTurn, ScriptedChatModel

    turns = [
        call("classify_journal_turn", intent="other", language="en", events=[]),
        call(
            "route_request",
            decision="ready",
            task="summary",
            metrics=["steps"],
            time_phrase="yesterday",
            baseline_phrase="",
            language="en",
            reason="none",
        ),
    ]
    model = ScriptedChatModel([ModelTurn(tool_calls=[c]) for c in turns])
    config = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        assistant_model_backend="vertex",
        vertex_project="local",
        assistant_allow_today_override=True,
    )
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    with TestClient(create_app(config, chat_model=model)) as client:
        seed(client, engine, headers, history(), JOURNAL)
        assert len(journal_rows(client, headers)) == 4
        answer = client.post(
            "/v1/assistant/ask",
            headers=headers,
            json=dict(question="Show my steps yesterday", timezone="UTC", today=str(TODAY)),
        ).json()
    assert ran(answer, "daily_summary")
    values = {
        card["provider"]: Decimal(row["value"])
        for card in answer["cards"]
        for row in card["rows"]
        if row["date"] == "2026-12-01"
    }
    # 2026-12-01 is day 61 of the history: 6000 + 250 * (61 % 9), plus 120 for Google Health.
    assert values == {"healthkit": 7750, "google_health": 7870}
    for case in COMPOUND_CASES:
        observations, journal = compound_fixture(case)
        assert all(o.provider == "google_health" for o in observations)
        assert len(journal) == sum(bool(case["fixture"].get(k)) for k in ("workout", "meal"))
