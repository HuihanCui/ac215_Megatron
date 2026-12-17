from uuid import uuid4

import pytest


@pytest.mark.parametrize(
    "note",
    [
        "Squats 3x8",
        "\u6df1\u8e72 3x8",
        "Sentadillas 3x8",
        "Squat 3 serie da 8",
        "Squats 3 séries de 8",
    ],
)
def test_localized_entry_journey(client, credentials, note):
    day = "2026-12-01"
    entry = dict(id=str(uuid4()), day=day, kind="workout", activity="squat", note=note)
    for _ in range(2):
        assert (
            client.post("/v1/journal/events", json=entry, headers=credentials[0]).status_code == 200
        )
    path = "/v1/journal/events?day=" + day
    assert client.get(path, headers=credentials[0]).json() == [
        entry | {"regions": ["quads", "glutes"]}
    ]
    assert client.get(path, headers=credentials[1]).json() == []
    assert (
        client.post(
            "/v1/journal/events", json=entry | {"note": "changed"}, headers=credentials[0]
        ).status_code
        == 409
    )


def test_edit_and_delete_individual_visitor_entries_preserve_batch_undo(
    migrated_database, credentials
):
    from fastapi.testclient import TestClient

    from healthops.assistant.model import ScriptedChatModel
    from healthops.config import Settings
    from healthops.main import create_app

    settings = Settings(
        database_url=migrated_database, data_mode="synthetic", assistant_allow_today_override=True
    )
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    owner = headers | {"X-HealthOps-Demo-Visitor": "a" * 64}
    other = headers | {"X-HealthOps-Demo-Visitor": "b" * 64}
    clock = {"today": "2026-11-30", "timezone": "UTC"}
    events = "/v1/journal/events"
    with TestClient(create_app(settings, chat_model=ScriptedChatModel([]))) as client:
        saved = client.post(
            "/v1/assistant/ask",
            headers=owner,
            json=clock | {"question": "Yesterday I did seated calf raises and I ate noodles."},
        )
        saved.raise_for_status()
        rows = {row["kind"]: row["id"] for row in saved.json()["journal_evidence"]}
        workout, meal = rows["workout"], rows["meal"]
        fields = dict(day="2026-11-27", kind="workout", note="Bench press", duration_text="5 min")
        for path, actor in [(f"{events}/{workout}", other), (f"{events}/{uuid4()}", owner)]:
            assert client.put(path, headers=actor, json=fields).status_code == 404
            assert client.delete(path, headers=actor).status_code == 404
        for kind in ("", "personal"):
            bad_headers = owner | {"X-HealthOps-Data-Kind": kind}
            assert (
                client.put(f"{events}/{workout}", headers=bad_headers, json=fields).status_code
                == 403
            )
            assert client.delete(f"{events}/{meal}", headers=bad_headers).status_code == 403

        for _ in range(2):
            updated = client.put(f"{events}/{workout}?timezone=UTC", headers=owner, json=fields)
            assert updated.json() == fields | {"id": workout, "activity": "bench_press"}
        day = client.get(events, headers=owner, params={"day": fields["day"]}).json()
        assert len(day) == 1 and day[0]["regions"] == ["chest", "triceps", "shoulders"]
        assert client.get(events, headers=other, params={"day": fields["day"]}).json() == []
        assert client.delete(f"{events}/{meal}", headers=owner).json() == {"id": meal, "deleted": 1}
        assert client.delete(f"{events}/{meal}", headers=owner).status_code == 404
        assert client.put(f"{events}/{meal}", headers=owner, json=fields).status_code == 404
        result = client.post(
            "/v1/assistant/ask",
            headers=owner,
            json=clock
            | {
                "question": "Undo my last entry",
                "journal_receipt": saved.json()["journal_receipt"],
            },
        )
        assert result.json()["answer"] == "Entry removed: 1"
        assert client.get(events, headers=owner, params={"day": fields["day"]}).json() == []


@pytest.mark.parametrize(
    "note, activity, regions",
    [
        ("trained chest", "chest_training", {"chest"}),
        ("trained my chest for 30 minutes", "chest_training", {"chest"}),
        ("Yesterday I worked on my shoulders", "shoulder_training", {"shoulders"}),
        ("I did not train my chest", "unknown", set()),
        ("trained back", "back_training", {"whole_back"}),
        ("trained shoulder", "shoulder_training", {"shoulders"}),
        ("trained shoulders", "shoulder_training", {"shoulders"}),
        ("trained shoulder presses", "shoulder_press", {"shoulders", "triceps"}),
        ("three squats", "squat", {"quads", "glutes"}),
        ("3x8 barbell back squats", "squat", {"quads", "glutes"}),
        ("I did ten push-ups in a row", "pushup", {"chest", "triceps"}),
        ("3 sets of push ups", "pushup", {"chest", "triceps"}),
        ("I did not do squats; I did pushups", "pushup", {"chest", "triceps"}),
        ("5 wide-grip PULL\u2011UPS", "pullup", {"lats", "biceps"}),
        ("weighted pullups", "pullup", {"lats", "biceps"}),
        ("three sets of dumbbell lateral raises", "lateral_raise", {"shoulders"}),
        ("leg curls", "leg_curl", {"hamstrings"}),
        ("seated calf raises", "seated_calf_raise", {"soleus", "gastrocnemius"}),
        ("trained back and biceps", "back_training", {"whole_back", "biceps"}),
        ("squats and pull-ups", "mixed_workout", {"quads", "glutes", "lats", "biceps"}),
        ("push-ups and biceps curls", "mixed_workout", {"chest", "triceps", "biceps"}),
        ("\u7ec3\u4e86\u80f8", "chest_training", {"chest"}),
        ("\u7ec3\u4e86\u80a9\u8180", "shoulder_training", {"shoulders"}),
        ("\u5f15\u4f53\u5411\u4e0a", "pullup", {"lats", "biceps"}),
        ("went back to the gym", "unknown", set()),
        ("squatter browsed a book", "unknown", set()),
    ],
)
def test_workout_note_resolution(note, activity, regions):
    from healthops.journal import resolve_exercise, workout_regions

    assert resolve_exercise(note) == activity
    assert set(workout_regions(activity, note)) == regions


def test_offline_workout_query_distinguishes_rows_from_streaks():
    from healthops.assistant.journal_intake import offline_workout_metric

    assert offline_workout_metric("Did I sleep well three days in a row last week?") is None
    query = offline_workout_metric("How was my sleep after barbell rows last week?")
    assert query.activity == "row"


def test_workout_edit_repairs_stale_activity_and_changes_workout_days(client, credentials, engine):
    from datetime import date

    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from healthops.assistant.workout_metrics import workout_rows
    from healthops.tools.local_days import LocalDayWindow

    headers = credentials[0]
    path = "/v1/journal/events"
    entry_id = str(uuid4())
    fields = dict(kind="workout", day="2026-11-29", note="trained legs", activity="leg_training")
    client.post(path, headers=headers, json=fields | {"id": entry_id}).raise_for_status()
    # Simulate a row saved by the old editor, without a migration or a new PUT.
    with engine.begin() as conn:
        owner = conn.scalar(
            text("UPDATE journal_events SET note='trained chest' WHERE id=:id RETURNING user_id"),
            {"id": entry_id},
        )

    def read():
        (row,) = client.get(path, params={"day": fields["day"]}, headers=headers).json()
        return row

    assert read()["activity"] == "chest_training"
    window = LocalDayWindow.from_dates("UTC", date(2026, 11, 29), date(2026, 11, 29), 1)
    with Session(engine) as session:
        assert not workout_rows(session, owner, window, "leg_training", "legs")
        assert len(workout_rows(session, owner, window, "chest_training", "chest")) == 1

    # An older client still sends the original dropdown value when it changes the note.
    url = f"{path}/{entry_id}"
    changed = fields | {"note": "trained shoulder", "duration_text": "20 minutes"}
    result = client.put(url, headers=headers, json=changed)
    assert result.json()["activity"] == "shoulder_training"
    assert read()["regions"] == ["shoulders"]
    with engine.connect() as conn:
        assert (
            conn.scalar(text("SELECT activity FROM journal_events WHERE id=:id"), {"id": entry_id})
            == "shoulder_training"
        )

    # A conflict must leave the original record intact.
    conflict = changed | {"activity": "plank"}
    assert client.put(url, headers=headers, json=conflict).status_code == 422
    assert read()["activity"] == "shoulder_training"

    custom = changed | {"note": "Custom movement", "activity": "unknown"}
    client.put(url, headers=headers, json=custom).raise_for_status()
    assert read() == custom | {"id": entry_id, "regions": []}
    client.put(url, headers=headers, json=custom | {"activity": "squat"}).raise_for_status()
    assert read() == custom | {"id": entry_id, "activity": "squat", "regions": ["quads", "glutes"]}

    # Mixed entries count once for each matching movement and broad training area.
    mixed = custom | {"note": "10 push-ups and 5 pull-ups"}
    client.put(url, headers=headers, json=mixed).raise_for_status()
    assert read()["activity"] == "mixed_workout"
    with Session(engine) as session:
        for activity in ("pushup", "pullup", "chest_training", "back_training"):
            assert len(workout_rows(session, owner, window, activity, "")) == 1
        assert not workout_rows(session, owner, window, "squat", "squat")


def test_entry_update_rejects_invalid_edits_without_changing_the_saved_row(client, credentials):
    events = "/v1/journal/events"
    headers = credentials[0]
    fields = dict(day="2026-11-29", kind="meal", activity="unknown", note="Noodles")
    entry = fields | {"id": str(uuid4())}
    client.post(events, headers=headers, json=entry).raise_for_status()
    path = f"{events}/{entry['id']}"
    for invalid in (
        {"day": "2999-01-01"},
        {"activity": "squat"},
        {"note": " "},
        {"id": str(uuid4())},
    ):
        assert client.put(path, json=fields | invalid, headers=headers).status_code == 422
    assert (
        client.put(path + "?timezone=Unknown/Zone", headers=headers, json=fields).status_code == 422
    )
    assert client.put(path, json=fields | {"kind": "workout"}, headers=headers).status_code == 409
    assert client.get(events, params={"day": fields["day"]}, headers=headers).json() == [
        entry | {"regions": ["digestive"]}
    ]


def test_journal_questions_through_ask(migrated_database, credentials):
    import json
    from pathlib import Path

    from fastapi.testclient import TestClient

    from healthops.assistant.model import ScriptedChatModel
    from healthops.config import Settings
    from healthops.main import create_app

    cases = [
        json.loads(line)
        for line in (Path(__file__).parents[1] / "eval/journal_tool_questions.synthetic.jsonl")
        .read_text()
        .splitlines()
    ]
    counts = {
        name: sum(c["required_operation"] == name for c in cases)
        for name in {c["required_operation"] for c in cases}
    }
    assert set(counts.values()) == {10}
    app = create_app(
        Settings(database_url=migrated_database, environment="local"),
        chat_model=ScriptedChatModel([]),
    )
    with TestClient(app) as browser:
        entry = dict(id=str(uuid4()), day="2026-12-01", kind="meal", note="Two eggs")
        assert (
            browser.post("/v1/journal/events", headers=credentials[0], json=entry).status_code
            == 200
        )
        for case in cases:
            if case["required_operation"] != "query_journal":
                continue
            response = browser.post(
                "/v1/assistant/ask",
                headers=credentials[0],
                json={"question": case["question"], "timezone": "UTC"},
            )
            assert response.status_code == 200
            result = response.json()
            expected = [entry["id"]] if case["question"].endswith(entry["day"]) else []
            assert [item["id"] for item in result["journal_evidence"]] == expected
            assert ("Two eggs" in result["answer"]) == bool(expected)


def test_assistant_records_reads_counts_and_undoes(migrated_database, credentials):
    from fastapi.testclient import TestClient

    from healthops.assistant.model import ScriptedChatModel
    from healthops.config import Settings
    from healthops.main import create_app

    app = create_app(
        Settings(
            database_url=migrated_database, environment="local", assistant_allow_today_override=True
        ),
        chat_model=ScriptedChatModel([]),
    )
    message = str(uuid4())
    with TestClient(app) as client:

        def ask(q, user=0, **kwargs):
            result = client.post(
                "/v1/assistant/ask",
                headers=credentials[user],
                json={
                    "question": q,
                    "timezone": "America/New_York",
                    "today": "2026-11-30",
                    "message_id": message,
                    **kwargs,
                },
            )
            assert result.status_code == 200, result.text
            return result.json()

        q = "\u6628\u5929\u505a\u4e86\u5750\u59ff\u63d0\u8e35，\u665a\u996d\u5403\u4e86\u9762"
        for _ in range(2):
            assert ask(q)["journal_receipt"] == message
        rows = client.get("/v1/journal/events?day=2026-11-29", headers=credentials[0]).json()
        assert len(rows) == 2
        assert {r for row in rows for r in row["regions"]} == {
            "soleus",
            "gastrocnemius",
            "digestive",
        }
        assert (
            len(
                ask(
                    "\u6211\u4e0a\u5468\u6709\u51e0\u5929\u8bb0\u5f55\u4e86\u817f\u90e8\u8bad\u7ec3？"
                )["journal_evidence"]
            )
            == 1
        )
        assert (
            ask(
                "\u628a\u521a\u624d\u7684\u52a8\u4f5c\u6539\u6210\u6df1\u8e72",
                journal_receipt=message,
            )["journal_receipt"]
            == message
        )
        corrected = client.get("/v1/journal/events?day=2026-11-29", headers=credentials[0]).json()
        assert {r for row in corrected for r in row["regions"]} == {"quads", "glutes", "digestive"}
        assert ask("Undo my last entry", user=1, journal_receipt=message)["answer"].endswith("0")
        assert ask("\u64a4\u9500\u521a\u624d\u7684\u8bb0\u5f55", journal_receipt=message)[
            "answer"
        ].endswith("2")


@pytest.mark.parametrize(
    "question",
    [
        "Yesterday I did seated calf raises and I ate noodles.",
        "\u6628\u5929\u505a\u4e86\u5750\u59ff\u63d0\u8e35，\u665a\u996d\u5403\u4e86\u9762",
        "Ayer hice elevaciones de talones sentado y comí fideos.",
        "Ieri ho fatto calf raise da seduto e ho mangiato pasta.",
        "Hier, j’ai fait des mollets assis et j’ai mangé des pâtes.",
    ],
)
def test_report_catalog_local_dates(question):
    from datetime import date

    from healthops.assistant.time_semantics import resolve
    from healthops.journal import parse_report

    clock = resolve("America/New_York", date(2026, 12, 1))
    _, rows = parse_report(question, clock, uuid4())
    assert [(r.kind, r.activity, r.day) for r in rows] == [
        ("workout", "seated_calf_raise", clock.yesterday),
        ("meal", "unknown", clock.yesterday),
    ]


def test_colloquial_journal_during_metric_clarification(migrated_database, credentials):
    from fastapi.testclient import TestClient
    from test_assistant_routing import decision

    from healthops.assistant.model import ScriptedChatModel
    from healthops.config import Settings
    from healthops.main import create_app

    model = ScriptedChatModel([decision("needs_clarification")])
    app = create_app(
        Settings(
            database_url=migrated_database, environment="local", assistant_allow_today_override=True
        ),
        chat_model=model,
    )
    with TestClient(app) as client:

        def ask(question, **extra):
            response = client.post(
                "/v1/assistant/ask",
                headers=credentials[0],
                json={
                    "question": question,
                    "today": "2026-12-01",
                    "timezone": "America/New_York",
                    **extra,
                },
            )
            assert response.status_code == 200, response.text
            return response.json()

        pending = ask("How have I been doing recently?")
        for question, activities in [
            ("\u6211\u6628\u5929\u5065\u8eab\u4e86", ["general_workout"]),
            ("\u6211\u6628\u5929\u7ec3\u817f\u4e86", ["leg_training"]),
            ("\u6628\u5929\u505a\u4e86\u5750\u59ff\u63d0\u8e35", ["seated_calf_raise"]),
            (
                "\u6628\u5929\u505a\u4e86\u5367\u63a8，\u53c8\u5403\u4e86\u6d77\u5357\u9e21\u996d",
                ["bench_press", "unknown"],
            ),
        ]:
            result = ask(
                question,
                **{
                    k: pending[k]
                    for k in ("conversation_id", "conversation_version")
                    if pending.get(k)
                },
            )
            pending = {}
            assert result["journal_receipt"]
            assert [r["activity"] for r in result["journal_evidence"]] == activities
        path = "/v1/journal/events?day=2026-11-30"
        rows = client.get(path, headers=credentials[0]).json()
        assert len(rows) == 5
        assert all(not r["regions"] for r in rows if r["activity"] == "general_workout")
        assert ("\u6d77\u5357\u9e21\u996d", ["digestive"]) in [
            (r["note"], r["regions"]) for r in rows
        ]
        assert ("\u5367\u63a8", ["chest", "triceps", "shoulders"]) in [
            (r["note"], r["regions"]) for r in rows
        ]
        assert client.get(path, headers=credentials[1]).json() == []


@pytest.mark.parametrize(
    "phrase",
    [
        "\u6211\u6628\u5929\u8fd8\u7ec3\u4e86\u4e94\u5206\u949f\u8179\u808c",
        "\u6628\u5929\u6211\u4e5f\u7ec3\u4e86\u4e94\u5206\u949f\u8179\u808c",
        "\u6211\u6628\u5929\u53c8\u7ec3\u4e86\u4e94\u5206\u949f\u8179\u808c",
    ],
)
def test_additive_core_workout(phrase):
    from datetime import date

    from healthops.assistant.time_semantics import resolve
    from healthops.journal import REGIONS, parse_report

    clock = resolve("America/New_York", date(2026, 12, 1))
    _, [entry] = parse_report(phrase, clock, uuid4())
    assert entry.day == clock.yesterday
    assert entry.note == "\u4e94\u5206\u949f\u8179\u808c"
    assert REGIONS[entry.activity] == ["core"]


@pytest.mark.parametrize("bad_field", [{"duration_text": "one hour"}, {"day": "2027-01-01"}])
def test_invalid_model_extraction_never_partially_writes(migrated_database, credentials, bad_field):
    from fastapi.testclient import TestClient
    from test_assistant import call

    from healthops.assistant.model import ModelTurn, ScriptedChatModel
    from healthops.config import Settings
    from healthops.main import create_app

    event = dict(
        kind="workout",
        day="2026-11-30",
        date_text="today",
        note="squats",
        activity="squat",
        duration_text="",
    )
    turn = ModelTurn(
        tool_calls=[
            call(
                "classify_journal_turn",
                intent="log",
                language="en",
                events=[event, event | bad_field],
            )
        ]
    )
    settings = Settings(
        database_url=migrated_database,
        assistant_model_backend="vertex",
        data_mode="synthetic",
        assistant_allow_today_override=True,
    )
    with TestClient(create_app(settings, chat_model=ScriptedChatModel([turn, turn]))) as client:
        result = client.post(
            "/v1/assistant/ask",
            headers=credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"},
            json={"question": "I finished squats today.", "timezone": "UTC", "today": "2026-11-30"},
        )
        assert result.status_code == 503
        assert client.get("/v1/journal/events?day=2026-11-30", headers=credentials[0]).json() == []


def test_model_journal_write_then_read(migrated_database, credentials):
    from fastapi.testclient import TestClient
    from test_assistant import call

    from healthops.assistant.model import ModelTurn, ScriptedChatModel
    from healthops.config import Settings
    from healthops.main import create_app

    day = "2026-11-29"
    workout = dict(
        kind="workout",
        day=day,
        date_text="yesterday",
        note="three minutes of rows",
        activity="row",
        duration_text="three minutes",
    )
    meal = dict(
        kind="meal",
        day=day,
        date_text="yesterday",
        note="a pear",
        activity="unknown",
        duration_text="",
    )
    log = call("classify_journal_turn", intent="log", language="en", events=[workout, meal])
    read = call("read_journal_day", day=day, date_text="yesterday", kind="workout", language="en")
    model = ScriptedChatModel([ModelTurn(tool_calls=[c]) for c in [log, read]])
    settings = Settings(
        database_url=migrated_database,
        assistant_model_backend="vertex",
        data_mode="synthetic",
        assistant_allow_today_override=True,
    )
    with TestClient(create_app(settings, chat_model=model)) as client:

        def ask(question):
            result = client.post(
                "/v1/assistant/ask",
                headers=credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"},
                json={"question": question, "today": "2026-11-30", "timezone": "UTC"},
            )
            result.raise_for_status()
            return result.json()

        result = ask("I put in three minutes of rows yesterday and grabbed a pear.")
        assert result["journal_receipt"] and len(result["journal_evidence"]) == 2
        result = ask("What was yesterday's workout?")
        assert not result.get("journal_receipt")
        (row,) = result["journal_evidence"]
        assert (row["activity"], row["duration_text"], row["regions"]) == (
            "row",
            "three minutes",
            ["back", "biceps"],
        )
        url = f"/v1/journal/events?day={day}"
        assert len(client.get(url, headers=credentials[0]).json()) == 2
        assert client.get(url, headers=credentials[1]).json() == []


def test_legacy_calf_note_resolves_on_read_and_retry(client, credentials, engine):
    from sqlalchemy import text

    entry = dict(id=str(uuid4()), day="2026-12-01", kind="workout", note="\u5750\u59ff\u63d0\u8e35")
    url = "/v1/journal/events"
    assert (
        client.post(url, headers=credentials[0], json=entry).json()["activity"]
        == "seated_calf_raise"
    )
    with engine.begin() as connection:
        connection.execute(text("UPDATE journal_events SET activity='unknown' WHERE id=:id"), entry)
    assert client.get(url, headers=credentials[0], params={"day": entry["day"]}).json() == [
        entry | {"activity": "seated_calf_raise", "regions": ["soleus", "gastrocnemius"]}
    ]
    assert client.post(url, headers=credentials[0], json=entry).status_code == 200
    meal = entry | {"kind": "meal", "id": str(uuid4())}
    assert client.post(url, headers=credentials[0], json=meal).json()["activity"] == "unknown"


def test_body_map_refines_each_area_without_losing_journal_entries(client, credentials):
    day = "2026-11-24"
    url = "/v1/journal/events"

    def log(activity, note):
        client.post(
            url,
            headers=credentials[0],
            json=dict(id=str(uuid4()), day=day, kind="workout", activity=activity, note=note),
        ).raise_for_status()

    def regions():
        rows = client.get(url, headers=credentials[0], params={"day": day}).json()
        return {r["note"]: set(r.get("display_regions", r["regions"])) for r in rows}

    log("leg_training", "leg day")
    log("back_training", "back day")
    assert regions() == {
        "leg day": {"quads", "glutes", "hamstrings", "gastrocnemius", "soleus"},
        "back day": {"lats", "traps", "lower_back"},
    }
    log("leg_training", "quads, biceps femoris and glutes")
    assert regions()["leg day"] == set()
    assert regions()["quads, biceps femoris and glutes"] == {"quads", "hamstrings", "glutes"}
    assert regions()["back day"] == {"lats", "traps", "lower_back"}
    log("unknown", "\u9ad8\u4f4d\u4e0b\u62c9")
    log("unknown", "unmapped movement")
    assert regions()["back day"] == set()
    assert regions()["\u9ad8\u4f4d\u4e0b\u62c9"] == {"lats"}
    assert regions()["unmapped movement"] == set()
    assert len(regions()) == 5


def test_model_classifies_correction_and_undo_in_any_wording(migrated_database, credentials):
    """On the Vertex path undo and correction come from the intake model, not fixed phrases."""
    from fastapi.testclient import TestClient
    from test_assistant import call

    from healthops.assistant.model import ModelTurn, ScriptedChatModel
    from healthops.config import Settings
    from healthops.main import create_app

    def event(note, activity, date_text):
        return dict(
            kind="workout",
            day="2026-11-30",
            date_text=date_text,
            note=note,
            activity=activity,
            duration_text="",
        )

    log = call(
        "classify_journal_turn",
        intent="log",
        language="en",
        events=[event("bench press", "bench_press", "today")],
    )
    correct = call(
        "classify_journal_turn",
        intent="correct",
        language="en",
        events=[event("lat pulldowns", "lat_pulldown", "")],
    )
    undo = call("classify_journal_turn", intent="undo", language="en", events=[])
    model = ScriptedChatModel([ModelTurn(tool_calls=[c]) for c in [log, correct, undo]])
    settings = Settings(
        database_url=migrated_database,
        assistant_model_backend="vertex",
        data_mode="synthetic",
        assistant_allow_today_override=True,
    )
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    with TestClient(create_app(settings, chat_model=model)) as client:

        def ask(question, **kwargs):
            result = client.post(
                "/v1/assistant/ask",
                headers=headers,
                json={"question": question, "today": "2026-11-30", "timezone": "UTC", **kwargs},
            )
            result.raise_for_status()
            return result.json()

        def rows():
            return client.get("/v1/journal/events?day=2026-11-30", headers=headers).json()

        receipt = ask("Did some bench press today.")["journal_receipt"]
        (saved,) = rows()
        # Neither wording below is one of the offline fixed commands.
        result = ask("Oops, it was lat pulldowns rather than bench.", journal_receipt=receipt)
        assert result["journal_receipt"] == receipt
        (corrected,) = rows()
        assert (corrected["id"], corrected["activity"], corrected["note"]) == (
            saved["id"],
            "lat_pulldown",
            "lat pulldowns",
        )
        result = ask("Scratch that entry, please.", journal_receipt=receipt)
        assert result["answer"] == "Entry removed: 1"
        assert rows() == []


@pytest.mark.parametrize(
    "events",
    [
        [],
        [dict(kind="meal", activity="unknown", note="lat pulldowns")],
        [dict(kind="workout", activity="unknown", note="lat pulldowns")],
    ],
)
def test_invalid_model_correction_changes_nothing(migrated_database, credentials, events):
    from fastapi.testclient import TestClient
    from test_assistant import call

    from healthops.assistant.model import ModelTurn, ScriptedChatModel
    from healthops.config import Settings
    from healthops.main import create_app

    events = [e | dict(day="2026-11-30", date_text="", duration_text="") for e in events]
    turn = ModelTurn(
        tool_calls=[call("classify_journal_turn", intent="correct", language="en", events=events)]
    )
    settings = Settings(
        database_url=migrated_database,
        assistant_model_backend="vertex",
        data_mode="synthetic",
        assistant_allow_today_override=True,
    )
    entry = dict(id=str(uuid4()), day="2026-11-30", kind="workout", activity="squat", note="x")
    with TestClient(create_app(settings, chat_model=ScriptedChatModel([turn, turn]))) as client:
        headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
        client.post("/v1/journal/events", json=entry, headers=headers).raise_for_status()
        result = client.post(
            "/v1/assistant/ask",
            headers=headers,
            json={
                "question": "Make that lat pulldowns.",
                "timezone": "UTC",
                "today": "2026-11-30",
                "journal_receipt": str(uuid4()),
            },
        )
        assert result.status_code == 503
        (row,) = client.get("/v1/journal/events?day=2026-11-30", headers=headers).json()
        assert row["activity"] == "squat"
