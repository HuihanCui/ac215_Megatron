"""Clock-controlled synthetic rollover, atomicity and isolation on the test database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from healthops import demo_data
from healthops.config import Settings
from healthops.main import create_app
from healthops.models import Observation, User
from healthops.repository import fingerprint
from healthops.schemas import Metric, ObservationBatch
from healthops.tools.contracts import DailySummaryParams
from healthops.tools.daily_summary import daily_summary_tool
from healthops.web_demo import ensure_manifest

END = date(2026, 11, 26)


def create_history(engine, end=END):
    with Session(engine) as session:
        user = User(display_name="Synthetic rolling test")
        session.add(user)
        session.flush()
        user_id = user.id
        demo_data.refresh_window(session, user_id, end, initialize=True)
        session.commit()
        return user_id


def stored(engine, user_id):
    with Session(engine) as session:
        return session.scalars(select(Observation).where(Observation.user_id == user_id)).all()


def test_shift_preserves_shape_across_year_and_dst_boundaries():
    for end in [date(2026, 11, 1), date(2026, 12, 31)]:
        first = demo_data.observations(end)
        shifted = demo_data.observations(end + timedelta(days=1))
        assert len(first) == len(shifted)
        for a, b in zip(first, shifted, strict=True):
            for field in ["provider", "metric", "value", "aggregation"]:
                assert a[field] == b[field]
            for field in ["started_at", "ended_at"]:
                local_a, local_b = (
                    datetime.fromisoformat(a[field]),
                    datetime.fromisoformat(b[field]),
                )
                assert local_b.date() == local_a.date() + timedelta(days=1)
                assert local_a.time() == local_b.time()
        days = {r["started_at"][:10] for r in first}
        assert min(days) == str(end - timedelta(days=29)) and max(days) == str(end)


def test_provider_differences_change_direction_and_have_distinct_missing_days():
    rows = demo_data.observations(END)
    for metric in ["steps", "resting_heart_rate", "sleep_duration"]:
        a, b = [
            {
                r["started_at"][:10]: r["value"]
                for r in rows
                if r["metric"] == metric and r["provider"] == provider
            }
            for provider in ["healthkit", "google_health"]
        ]
        differences = [a[d] - b[d] for d in a.keys() & b.keys()]
        assert min(differences) < 0 < max(differences)
        assert len(set(differences)) >= 6
        assert a.keys() != b.keys()


@pytest.mark.parametrize(
    "version,start", [("web-demo-v1", "2026-10-14"), ("web-demo-v2", "2026-10-26")]
)
def test_legacy_manifest_is_explicitly_upgraded(tmp_path, version, start):
    (tmp_path / "demo.json").write_text(
        '{"version":"' + version + '","timezone":"America/New_York",'
        '"start_date":"' + start + '","end_date":"2026-11-24"}'
    )
    metadata = ensure_manifest(tmp_path, END)
    assert metadata == demo_data.window_metadata(END)
    assert ensure_manifest(tmp_path, END, rolling=False)["rolling_dates"] is False


def test_rollover_is_atomic_idempotent_and_preserves_other_records(engine):
    user_id = create_history(engine)
    other = create_history(engine)
    other_ids = {r.id for r in stored(engine, other)}
    original_ids = {r.id for r in stored(engine, user_id)}
    record = ObservationBatch(observations=demo_data.observations(END)).observations[0]
    record = record.model_copy(
        update={"source_record_id": "unmanaged-fixture", "source_device": "test-device"}
    )
    with Session(engine) as session:
        unrelated = Observation(
            user_id=user_id, payload_hash=fingerprint(record), **record.model_dump()
        )
        session.add(unrelated)
        session.flush()
        unrelated_id = unrelated.id
        session.commit()
        result = demo_data.refresh_window(session, user_id, END)
        assert result["inserted"] == 0
        session.commit()
        demo_data.refresh_window(session, user_id, END + timedelta(days=2))
        session.rollback()
    assert {r.id for r in stored(engine, user_id)} == original_ids | {unrelated_id}
    with Session(engine) as session:
        demo_data.refresh_window(session, user_id, END + timedelta(days=2))
        session.commit()
    after = stored(engine, user_id)
    assert len(after) == len(original_ids) + 1
    assert unrelated_id in {r.id for r in after}
    assert {r.id for r in stored(engine, other)} == other_ids
    managed = [r for r in after if r.source_device == demo_data.DEVICE]
    assert max(
        r.started_at.astimezone(demo_data.ZoneInfo(demo_data.ZONE)).date() for r in managed
    ) == END + timedelta(days=2)
    # Every generated metric is actually usable by the real daily-summary tool.
    with Session(engine) as session:
        for metric in Metric:
            result = daily_summary_tool(
                session,
                user_id,
                DailySummaryParams(
                    metric=metric,
                    timezone=demo_data.ZONE,
                    start_date=END + timedelta(days=2),
                    end_date=END + timedelta(days=2),
                ),
            )
            assert {p.provider for p in result.providers} == {
                p for p, metrics in demo_data.PROVIDER_METRICS.items() if metric in metrics
            }
            assert not result.warnings
            assert all(
                p.days[0].sample_count
                or p.days[0].daily_summary_count
                or p.days[0].daily_total_count
                for p in result.providers
            )


def test_concurrent_refreshes_create_one_window(engine):
    user_id = create_history(engine)

    def refresh(_):
        with Session(engine) as session:
            result = demo_data.refresh_window(session, user_id, END + timedelta(days=1))
            session.commit()
            return result["inserted"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        counts = list(pool.map(refresh, range(4)))
    assert sum(c > 0 for c in counts) == 1
    assert len(stored(engine, user_id)) == len(demo_data.observations(END))


def test_api_rollover_uses_server_date_and_requires_managed_synthetic_identity(
    engine, migrated_database, credentials, monkeypatch
):
    settings = Settings(
        database_url=migrated_database, data_mode="synthetic", demo_rolling_dates=True
    )
    monkeypatch.setattr(demo_data, "today", lambda: END)
    with TestClient(create_app(settings)) as client:
        assert client.post("/v1/demo/refresh").status_code == 401
        assert client.post("/v1/demo/refresh", headers=credentials[0]).status_code == 409
        user_id = UUID(client.get("/v1/me", headers=credentials[0]).json()["id"])
        with Session(engine) as session:
            demo_data.refresh_window(session, user_id, END - timedelta(days=2), initialize=True)
            session.commit()
        response = client.post("/v1/demo/refresh", headers=credentials[0])
        assert response.status_code == 200
        assert response.json() == demo_data.window_metadata(END)
        assert client.post("/v1/demo/refresh", headers=credentials[1]).status_code == 409
    with TestClient(create_app(Settings(database_url=migrated_database))) as client:
        assert client.post("/v1/demo/refresh", headers=credentials[0]).status_code == 404
    for mode in ["personal", "development"]:
        with pytest.raises(ValueError, match="isolated synthetic"):
            create_app(
                Settings(database_url=migrated_database, data_mode=mode, demo_rolling_dates=True)
            )
    with pytest.raises(ValueError, match="isolated synthetic"):
        create_app(
            Settings(
                database_url="postgresql+psycopg://unused/healthops",
                data_mode="synthetic",
                demo_rolling_dates=True,
            )
        )


def test_all_metrics_match_the_supported_source_units_and_ranges():
    rows = ObservationBatch(observations=demo_data.observations(END)).observations
    assert {r.metric for r in rows} == set(Metric)
    for provider, metrics in demo_data.PROVIDER_METRICS.items():
        assert {r.metric.value for r in rows if r.provider == provider} == metrics
    assert all(r.aggregation == "daily_summary" for r in rows if r.metric == Metric.HRV_RMSSD)
    assert all(r.aggregation == "sample" for r in rows if r.metric == Metric.HRV_SDNN)
