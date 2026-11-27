import json
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from healthops.cli import create_user
from healthops.config import Settings
from healthops.models import ApiToken
from healthops.schemas import ObservationBatch
from healthops.web_demo import ensure_credentials, ensure_manifest, observations, validate_target


def test_seed_is_valid_deterministic_and_contains_real_gaps_and_zero():
    end = date(2026, 11, 24)
    rows = observations(end)
    assert rows == observations(end)
    ObservationBatch(observations=rows)
    assert 0 < len(rows) < 500
    ids = {(r["provider"], r["source_record_id"], r["metric"]) for r in rows}
    assert len(ids) == len(rows)
    assert any(r["metric"] == "steps" and r["value"] == 0 for r in rows)
    steps_dates = {r["started_at"][:10] for r in rows if r["metric"] == "steps"}
    assert "2026-11-21" not in steps_dates
    # Daily local-midnight steps respect the DST transition rather than adding 86400 UTC seconds.
    r = next(r for r in rows if r["metric"] == "steps" and r["started_at"].startswith("2026-11-01"))
    assert (
        datetime.fromisoformat(r["started_at"]).utcoffset()
        != datetime.fromisoformat(r["ended_at"]).utcoffset()
    )


def test_manifest_tracks_30_day_window_and_keeps_credentials_private(tmp_path):
    first = ensure_manifest(tmp_path, date(2026, 11, 24))
    again = ensure_manifest(tmp_path, date(2026, 12, 15))
    assert first != again
    assert first["end_date"] == "2026-11-24"
    assert first["start_date"] == "2026-10-26"
    assert again["end_date"] == "2026-12-15"
    assert again["start_date"] == "2026-11-16"
    assert again["rolling_dates"] is True
    assert "token" not in json.loads((tmp_path / "demo.json").read_text())
    assert (tmp_path / "demo.json").stat().st_mode & 0o777 == 0o644


def test_manifest_version_mismatch_refuses_silent_reseed(tmp_path):
    (tmp_path / "demo.json").write_text('{"version": "other"}')
    with pytest.raises(ValueError):
        ensure_manifest(tmp_path, date(2026, 11, 24))


def test_manifest_date_range_mismatch_refuses_silent_reseed(tmp_path):
    data = ensure_manifest(tmp_path, date(2026, 11, 24))
    data["start_date"] = "2026-01-01"
    (tmp_path / "demo.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="date range"):
        ensure_manifest(tmp_path, date(2026, 12, 15))


def test_initializer_accepts_only_isolated_local_synthetic_stack():
    settings = Settings(
        database_url="postgresql+psycopg://u:p@demo-db/healthops_web_demo", data_mode="synthetic"
    )
    validate_target(settings, "http://demo-api:8000")
    for overrides, url in [
        ({"data_mode": "personal"}, "http://demo-api:8000"),
        ({"database_url": "postgresql+psycopg://u:p@localhost/healthops"}, "http://demo-api:8000"),
        ({}, "https://cloud.run.app"),
        ({}, "http://demo-api:8000/path"),
    ]:
        with pytest.raises(ValueError):
            validate_target(
                settings.model_copy(update=overrides)
                if "database_url" not in overrides
                else Settings(data_mode="synthetic", **overrides),
                url,
            )


@pytest.mark.parametrize("reason", ["expired", "revoked", "valid"])
def test_credential_renewal_preserves_account_and_replay_state(engine, tmp_path, reason):
    with Session(engine) as session:
        path = tmp_path / "credentials.json"
        create_user(session, "Synthetic web demo", path, days=30)
        before = json.loads(path.read_text())
        old = session.get(ApiToken, UUID(before["token_id"]))
        if reason == "expired":
            old.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        elif reason == "revoked":
            old.revoked = True
        session.commit()
        manifest = ensure_manifest(tmp_path, date(2026, 11, 24))
        after = ensure_credentials(session, tmp_path)
        assert after["user_id"] == before["user_id"]
        assert (after["token"] == before["token"]) == (reason == "valid")
        assert path.stat().st_mode & 0o777 == 0o600
        assert ensure_manifest(tmp_path, date(2026, 11, 24)) == manifest
        assert ensure_credentials(session, tmp_path) == after
        if reason != "valid":
            session.refresh(old)
            assert old.revoked


def test_credential_identity_mismatch_is_not_silently_replaced(engine, tmp_path):
    with Session(engine) as session:
        path = tmp_path / "credentials.json"
        create_user(session, "Synthetic web demo", path, days=30)
        credential = json.loads(path.read_text())
        credential["token"] = "wrong-synthetic-token"
        path.write_text(json.dumps(credential))
        with pytest.raises(ValueError, match="do not match"):
            ensure_credentials(session, tmp_path)
