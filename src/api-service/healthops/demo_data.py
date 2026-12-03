"""Deterministic 30-day synthetic history and atomic, account-scoped date rollover."""

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from healthops.models import Observation
from healthops.repository import fingerprint
from healthops.schemas import UNITS, ObservationIn

ZONE = "America/New_York"
VERSION = "web-demo-v3"
DAYS = 30
DEVICE = "synthetic-web-demo"
# Model the current ingestion paths, not every capability of a wearable device.
PROVIDER_METRICS = {
    "healthkit": {
        "steps",
        "resting_heart_rate",
        "sleep_duration",
        "heart_rate",
        "hrv_sdnn",
        "exercise_duration",
    },
    "google_health": {"steps", "resting_heart_rate", "sleep_duration", "hrv_rmssd"},
}
POINT_METRICS = {"heart_rate", "resting_heart_rate", "hrv_sdnn", "hrv_rmssd"}


def today() -> date:
    return datetime.now(ZoneInfo(ZONE)).date()


def window_metadata(end: date, *, rolling: bool = True) -> dict:
    return {
        "version": VERSION,
        "timezone": ZONE,
        "start_date": str(end - timedelta(days=DAYS - 1)),
        "end_date": str(end),
        "rolling_dates": rolling,
    }


def observations(end: date) -> list[dict]:
    """Replay the paired cohort member on the requested local calendar."""
    sample = json.loads(Path(__file__).with_name("demo-cohort-sample.json").read_text())
    shift = end - date.fromisoformat(sample["end"])
    zone = ZoneInfo(ZONE)
    rows = []
    for index, (provider, metric, value, aggregation, start, stop) in enumerate(sample["rows"]):
        if metric not in PROVIDER_METRICS[provider]:
            continue
        started, ended = (
            (datetime.fromisoformat(stamp) + shift).replace(tzinfo=zone) for stamp in (start, stop)
        )
        rows.append(
            {
                "provider": provider,
                "source_record_id": f"{VERSION}-{sample['user']}-{index}-{end}",
                "source_device": DEVICE,
                "metric": metric,
                "value": value,
                "unit": UNITS[metric],
                "started_at": started.isoformat(),
                "ended_at": ended.isoformat(),
                "source_timezone": ZONE,
                "aggregation": aggregation,
            }
        )
    return rows


def refresh_window(session: Session, user_id: UUID, end: date, *, initialize=False) -> dict:
    """Replace only generator-owned rows in the caller's transaction; never commit here."""
    records = [ObservationIn.model_validate(row) for row in observations(end)]
    expected = {(r.provider, r.source_record_id, r.metric): fingerprint(r) for r in records}
    # Shared across replicas. Recheck after acquiring the transaction lock, not before it.
    session.execute(text("SELECT pg_advisory_xact_lock(2154002)"))
    owned = (
        Observation.user_id == user_id,
        Observation.source_device == DEVICE,
        or_(
            Observation.source_record_id.startswith("web-demo-v1-"),
            Observation.source_record_id.startswith("web-demo-v2-"),
            Observation.source_record_id.startswith(VERSION + "-"),
        ),
    )
    existing = session.scalars(select(Observation).where(*owned)).all()
    if not existing and not initialize:
        raise ValueError("This account has no managed demo history")
    actual = {(r.provider, r.source_record_id, r.metric): r.payload_hash for r in existing}
    if actual == expected:
        return {"received": len(records), "inserted": 0, "duplicates": len(records)}
    session.execute(delete(Observation).where(*owned))
    session.add_all(
        [
            Observation(
                user_id=user_id,
                payload_hash=expected[(r.provider, r.source_record_id, r.metric)],
                **r.model_dump(),
            )
            for r in records
        ]
    )
    session.flush()
    return {"received": len(records), "inserted": len(records), "duplicates": 0}
