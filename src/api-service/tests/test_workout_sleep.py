from uuid import uuid4

from fastapi.testclient import TestClient

from healthops.assistant.model import ScriptedChatModel
from healthops.config import Settings
from healthops.main import create_app

QUESTION = (
    "How did I sleep after leg day last week? If I slept less than usual, "
    "check whether I also went to bed later on those nights."
)


def test_sleep_after_logged_leg_days(migrated_database, credentials, record):
    app = create_app(
        Settings(
            database_url=migrated_database, environment="local", assistant_allow_today_override=True
        ),
        chat_model=ScriptedChatModel([]),
    )
    with TestClient(app) as client:
        alice, bob = credentials

        def log(day, activity, note, who=alice):
            result = client.post(
                "/v1/journal/events",
                headers=who,
                json=dict(day=day, kind="workout", activity=activity, note=note, id=str(uuid4())),
            )
            result.raise_for_status()

        def ask(who, question=QUESTION, **kwargs):
            response = client.post(
                "/v1/assistant/ask",
                headers=who,
                json=dict(question=question, timezone="UTC", today="2026-12-02", **kwargs),
            )
            response.raise_for_status()
            return response.json()

        log(
            "2026-11-27",
            "leg_training",
            "\u4e0a\u5468\u4e94\u6211\u7ec3\u4e86\u80a1\u56db\u5934\u808c\u80a1\u4e8c\u5934\u808c\u548c\u81c0\u5927\u808c",
        )
        log("2026-11-29", "leg_training", "leg day")
        log("2026-11-26", "bench_press", "bench")
        log("2026-11-25", "leg_training", "leg workout", bob)
        for day, expected in [("27", {"glutes", "hamstrings", "quads"}), ("29", {"legs"})]:
            rows = client.get("/v1/journal/events?day=2026-11-" + day, headers=alice).json()
            assert set(rows[0]["regions"]) == expected

        records = []
        for start, end, hours, provider, aggregation in [
            ("20T23", "21T07", 8, "healthkit", "interval_total"),
            ("28T01", "28T07", 6, "healthkit", "interval_total"),
            ("29T22", "30T07", 9, "healthkit", "interval_total"),
            ("20T00", "21T00", 8, "google_health", "daily_total"),
            ("27T00", "28T00", 6, "google_health", "daily_total"),
        ]:
            records.append(
                record
                | dict(
                    source_record_id=str(uuid4()),
                    provider=provider,
                    aggregation=aggregation,
                    metric="sleep_duration",
                    value=hours * 3600,
                    unit="s",
                    started_at=f"2026-11-{start}:00:00Z",
                    ended_at=f"2026-11-{end}:00:00Z",
                    source_timezone="UTC",
                )
            )
        client.post(
            "/v1/observations/batch", headers=alice, json={"observations": records}
        ).raise_for_status()
        result = ask(alice)
        assert result["status"] == "answered"
        data = result["workout_sleep"]
        assert data["training_dates"] == ["2026-11-27", "2026-11-29"]
        assert (data["baseline_start"], data["baseline_end"]) == ("2026-11-09", "2026-11-22")
        daily, short, long = data["comparisons"]
        assert daily["shorter"] and "sleep_start" not in daily
        assert (
            short["later"] and short["sleep_start"] == "01:00" and short["usual_start"] == "23:00"
        )
        assert not long["shorter"] and "later" not in long
        simple = ask(alice, "How did I sleep after leg day last week? Did I sleep less than usual?")
        assert simple["status"] == "answered"
        compared = simple["workout_sleep"]["comparisons"]
        assert [row["shorter"] for row in compared] == [
            row["shorter"] for row in data["comparisons"]
        ]
        assert all("later" not in row for row in compared)
        assert len(ask(alice, provider="google_health")["workout_sleep"]["comparisons"]) == 1
        assert ask(bob)["status"] == "insufficient_data"
        assert ask(bob)["workout_sleep"]["training_dates"] == ["2026-11-25"]
