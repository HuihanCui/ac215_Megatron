"""Initialize one local synthetic demo, freezing its dates on the first invocation.

This is operator tooling, never a public route. It does not read the evaluation corpus,
download datasets, or contact a cloud database. Data enters through the production upload API.
"""

import argparse
import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from healthops.auth import hash_token
from healthops.cli import create_user, issue_token
from healthops.config import Settings
from healthops.db import build_engine
from healthops.models import ApiToken, User

ZONE = "America/New_York"
VERSION = "web-demo-v1"


def observations(end: date) -> list[dict]:
    """42 days, two providers, explicit gaps and a genuine zero-step day."""
    rows = []
    for offset in range(42):
        day = end - timedelta(days=41 - offset)
        if (end - day).days in {3, 10, 17}:
            continue
        for provider in ("healthkit", "google_health"):
            if provider == "healthkit" and (end - day).days == 5:
                continue
            bias = 200 if provider == "google_health" else 0
            values = {
                "steps": (0 if (end - day).days == 2 else 4200 + offset % 8 * 350 + bias),
                "resting_heart_rate": 54 + offset % 5 + (1 if bias else 0),
                "sleep_duration": 6 * 3600 + offset % 5 * 900 + (300 if bias else 0),
            }
            for metric, value in values.items():
                start = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(ZONE))
                if metric == "resting_heart_rate":
                    start += timedelta(hours=6)
                    stop, aggregation, unit = start, "sample", "bpm"
                elif metric == "sleep_duration":
                    start -= timedelta(hours=1)
                    stop, aggregation, unit = (
                        start + timedelta(seconds=value),
                        "interval_total",
                        "s",
                    )
                else:
                    stop, aggregation, unit = start + timedelta(days=1), "daily_total", "count"
                rows.append(
                    {
                        "provider": provider,
                        "source_record_id": f"{VERSION}-{provider}-{metric}-{day}",
                        "source_device": "synthetic-web-demo",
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


def ensure_manifest(folder: Path, end: date) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "demo.json"
    if path.exists():
        data = json.loads(path.read_text())
        if data.get("version") != VERSION or data.get("timezone") != ZONE:
            raise ValueError("Unexpected demo manifest. Use a separate demo directory.")
        saved_end = date.fromisoformat(data["end_date"])
        if date.fromisoformat(data["start_date"]) != saved_end - timedelta(days=41):
            raise ValueError("Unexpected demo date range. Preserve the original manifest.")
        return data
    data = {
        "version": VERSION,
        "timezone": ZONE,
        "start_date": str(end - timedelta(days=41)),
        "end_date": str(end),
    }
    temporary = folder / "demo.json.tmp"
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    os.chmod(temporary, 0o644)  # Public dates only; no account identity or credentials.
    temporary.replace(path)
    return data


def validate_target(settings: Settings, api_url: str):
    db = make_url(settings.database_url.get_secret_value())
    api = httpx.URL(api_url)
    if (
        settings.environment != "local"
        or settings.data_mode != "synthetic"
        or db.database != "healthops_web_demo"
        or db.host not in {"demo-db", "127.0.0.1", "localhost"}
        or api.scheme != "http"
        or api.host not in {"demo-api", "127.0.0.1", "localhost"}
        or api.userinfo
        or api.query
        or api.fragment
        or api.path not in {"", "/"}
    ):
        raise ValueError("Bootstrap requires the isolated local synthetic web-demo stack.")


def ensure_credentials(session: Session, folder: Path) -> dict:
    """Preserve identity; renew expired/revoked credentials under the bootstrap lock."""
    path = folder / "credentials.json"
    if not path.exists():
        if session.scalar(select(User.id).limit(1)) is not None:
            raise ValueError("Demo credentials missing for an existing database.")
        create_user(session, "Synthetic web demo", path, days=30)
    credential = json.loads(path.read_text())
    token = session.get(ApiToken, UUID(credential["token_id"]))
    if (
        token is None
        or str(token.user_id) != credential["user_id"]
        or token.token_hash != hash_token(credential["token"])
    ):
        raise ValueError("Demo credentials do not match the database. Preserve both together.")
    if token.revoked or token.expires_at <= datetime.now(UTC) + timedelta(days=1):
        temporary = folder / "credentials.next.json"
        # A previous interrupted renewal may leave this file. The existing identity remains
        # authoritative; discard only this initializer-owned temporary file before retrying.
        temporary.unlink(missing_ok=True)
        token.revoked = True
        issue_token(session, token.user_id, temporary, days=30)
        temporary.replace(path)
        credential = json.loads(path.read_text())
    os.chmod(path, 0o600)
    return credential


def initialize(settings: Settings, api_url: str, folder: Path, end: date):
    validate_target(settings, api_url)
    engine = build_engine(settings.database_url.get_secret_value())
    try:
        with engine.connect() as connection, Session(bind=connection) as session:
            # Session-level lock remains held across create_user's transaction commit.
            connection.execute(text("SELECT pg_advisory_lock(2154001)"))
            connection.commit()
            try:
                manifest = ensure_manifest(folder, end)
                credential = ensure_credentials(session, folder)
                with httpx.Client(base_url=api_url, timeout=60, trust_env=False) as client:
                    headers = {
                        "Authorization": f"Bearer {credential['token']}",
                        "X-HealthOps-Data-Kind": "synthetic",
                    }
                    me = client.get("/v1/me", headers=headers)
                    me.raise_for_status()
                    if (
                        me.json().get("data_mode") != "synthetic"
                        or me.json().get("id") != credential["user_id"]
                    ):
                        raise ValueError("Demo account or environment mismatch.")
                    rows = observations(date.fromisoformat(manifest["end_date"]))
                    result = client.post(
                        "/v1/observations/batch", headers=headers, json={"observations": rows}
                    )
                    result.raise_for_status()
                    return result.json()
            finally:
                session.rollback()
                connection.execute(text("SELECT pg_advisory_unlock(2154001)"))
                connection.commit()
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://demo-api:8000")
    parser.add_argument("--output-dir", type=Path, default=Path("/demo-state"))
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=datetime.now(ZoneInfo(ZONE)).date() - timedelta(days=1),
    )
    args = parser.parse_args()
    try:
        result = initialize(Settings(), args.api_url, args.output_dir, args.end_date)
    except Exception as exc:
        # Network and SQL exception messages can contain tokens or database credentials.
        print(
            f"Demo initialization failed ({type(exc).__name__}). "
            "Check local demo state and token expiry."
        )
        raise SystemExit(1) from None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
