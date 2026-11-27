"""Deterministic 30-day synthetic history and atomic, account-scoped date rollover."""

import math
import random
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from healthops.models import Observation
from healthops.repository import fingerprint
from healthops.schemas import UNITS, ObservationBatch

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
        "active_energy",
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
    """A stable shape shifted by calendar days; independent, bounded device noise and gaps."""
    rows = []
    for provider, seed, missing in [
        ("healthkit", 215501, {3, 5, 12, 20, 26}),
        ("google_health", 215502, {3, 9, 17, 24}),
    ]:
        rng = random.Random(seed)
        for offset in range(DAYS):
            age = DAYS - 1 - offset
            day = end - timedelta(days=age)
            # A shared activity pattern, with each device independently over/under-recording.
            values = {
                "steps": max(
                    0, round(6200 + 2100 * math.sin(offset * 0.8) + rng.randint(-1900, 1900))
                ),
                "resting_heart_rate": 59 + round(3 * math.sin(offset * 0.65)) + rng.randint(-4, 4),
                "sleep_duration": (
                    420 + round(35 * math.sin(offset * 0.55)) + rng.randrange(-55, 56, 5)
                )
                * 60,
            }
            # Separate RNG preserves the existing three curves when metrics are added.
            extra = random.Random(seed + 10000 + offset)
            values.update(
                {
                    "heart_rate": 76 + round(7 * math.sin(offset * 0.7)) + extra.randint(-9, 9),
                    "hrv_sdnn": 48 + round(9 * math.sin(offset * 0.4)) + extra.randint(-12, 12),
                    "hrv_rmssd": 35 + round(8 * math.sin(offset * 0.6)) + extra.randint(-10, 10),
                    "active_energy": max(
                        0, 380 + round(120 * math.sin(offset * 0.8)) + extra.randint(-110, 110)
                    ),
                    "exercise_duration": max(
                        0, 28 + round(16 * math.sin(offset * 0.8)) + extra.randint(-12, 12)
                    )
                    * 60,
                }
            )
            if age == 2:
                values["steps"] = 0
            if age in missing:
                continue
            for metric, value in values.items():
                if metric not in PROVIDER_METRICS[provider]:
                    continue
                extra_gaps = {
                    ("healthkit", "sleep_duration"): {7, 19},
                    ("google_health", "sleep_duration"): {5, 15},
                    ("healthkit", "resting_heart_rate"): {8, 22},
                    ("google_health", "resting_heart_rate"): {13, 27},
                    ("healthkit", "heart_rate"): {6, 18},
                    ("healthkit", "hrv_sdnn"): {4, 16, 23},
                    ("google_health", "hrv_rmssd"): {6, 14, 22},
                    ("healthkit", "active_energy"): {10, 21},
                    ("healthkit", "exercise_duration"): {11, 18},
                }
                if age in extra_gaps.get((provider, metric), set()):
                    continue
                start = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(ZONE))
                unit = UNITS[metric]
                if metric in POINT_METRICS:
                    if provider == "google_health":
                        stop, aggregation = start + timedelta(days=1), "daily_summary"
                    else:
                        start += timedelta(hours=6)
                        stop, aggregation = start, "sample"
                else:
                    # Synthetic vendor totals in API units; never invented overnight samples.
                    stop, aggregation = start + timedelta(days=1), "daily_total"
                rows.append(
                    {
                        "provider": provider,
                        "source_record_id": f"{VERSION}-{provider}-{metric}-{day}",
                        "source_device": DEVICE,
                        "metric": metric,
                        "value": value,
                        "unit": unit,
                        "started_at": start.isoformat(),
                        "ended_at": stop.isoformat(),
                        "source_timezone": ZONE,
                        "aggregation": aggregation,
                    }
                )
    return rows


def refresh_window(session: Session, user_id: UUID, end: date, *, initialize=False) -> dict:
    """Replace only generator-owned rows in the caller's transaction; never commit here."""
    records = ObservationBatch(observations=observations(end)).observations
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
