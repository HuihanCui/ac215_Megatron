"""HTTP integration on real PostgreSQL: upload -> tools -> reconcile -> ask, one app, one token.

What is real here: the FastAPI app built by `create_app` from `Settings`, Alembic-migrated
PostgreSQL, bearer authentication, the tools, and the CPU `TransformerPredictor` loading a
checksum-pinned checkpoint through the production configuration path (`reconcile_model_dir`).
The checkpoint is a small fixture with the production architecture: the trained weights live in
the bucket and enter the API image at build time, never Git. What is scripted: the LLM, because
CI has no model server; its wiring (router, tool calls, verification, cards) runs for real.
One test points the real Ollama adapter at a closed port to record what callers see while the
model VM is stopped.
"""

import socket
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from fixture_checkpoint import write_checkpoint
from test_assistant import call
from test_assistant_routing import decision
from test_reconcile_api import insert

from healthops.assistant.model import MODEL_UNAVAILABLE, ModelTurn, ScriptedChatModel
from healthops.config import Settings
from healthops.main import create_app

pytestmark = pytest.mark.integration

DAY = "2026-08-20"
RECONCILE = {"metric": "steps", "date": DAY, "timezone": "UTC"}


def paired_batch(days: int) -> dict:
    """Deterministic record IDs so the same batch can be replayed and recognised."""
    observations = []
    for i in range(days):
        start = datetime(2026, 8, 20, tzinfo=UTC) - timedelta(days=i)
        for provider, value in (("healthkit", 6000), ("google_health", 10000)):
            observations.append(
                dict(
                    provider=provider,
                    source_record_id=f"flow-{provider}-{start.date()}",
                    source_device="synthetic-device",
                    metric="steps",
                    value=value,
                    unit="count",
                    started_at=start.isoformat(),
                    ended_at=(start + timedelta(days=1)).isoformat(),
                    source_timezone="UTC",
                    aggregation="daily_total",
                )
            )
    return {"observations": observations}


def closed_port() -> int:
    """A localhost port nothing listens on: bind, read the number, release it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_app_serves_the_pinned_checkpoint_over_http(migrated_database, credentials, tmp_path):
    """Settings -> TransformerPredictor -> /v1/tools/reconcile, with the manifest echoed back."""
    pytest.importorskip("torch")
    manifest = write_checkpoint(tmp_path)
    settings = Settings(
        database_url=migrated_database, environment="local", reconcile_model_dir=str(tmp_path)
    )
    with TestClient(create_app(settings)) as client:
        alice, bob = credentials
        insert(client, alice, days=14)
        response = client.get("/v1/tools/reconcile", params=RECONCILE, headers=alice)
        assert response.status_code == 200, response.text
        body = response.json()
        # The response names exactly the artifact the process loaded.
        assert body["model_version"] == manifest["model_version"] == "fixture"
        assert body["data_version"] == manifest["data_version"]
        assert body["artifact_sha256"] == manifest["sha256"]["transformer.pt"]
        assert body["window_days"] == 14 and body["history_days"] == 14
        assert body["window_days_with_any"] == 14 and body["window_days_with_both"] == 14
        q05, q50, q95 = (float(body[k]) for k in ("q05", "q50", "q95"))
        assert 0 <= q05 <= q50 <= q95
        readings = {p["provider"]: p for p in body["providers"]}
        assert float(readings["healthkit"]["value"]) == 6000
        assert float(readings["google_health"]["value"]) == 10000
        assert float(readings["healthkit"]["deviation"]) == pytest.approx(6000 - q50, abs=0.01)
        assert body["attribution"] in ("healthkit", "google_health", None)
        for warning in ("history_short", "sparse_window", "single_device", "no_reading_on_date"):
            assert warning not in body["warnings"]
        # Another token never sees Alice's readings or an estimate built on them.
        other = client.get("/v1/tools/reconcile", params=RECONCILE, headers=bob).json()
        assert other["q50"] is None and other["window_days_with_any"] == 0


def test_app_refuses_to_start_on_a_tampered_checkpoint(migrated_database, tmp_path):
    """A checksum mismatch stops the process at startup; it never serves a different model."""
    pytest.importorskip("torch")
    write_checkpoint(tmp_path)
    (tmp_path / "meta.json").write_text("{}")
    settings = Settings(
        database_url=migrated_database, environment="local", reconcile_model_dir=str(tmp_path)
    )
    with pytest.raises(ValueError, match="checksum mismatch"):
        create_app(settings)


def test_ask_reports_the_model_unavailable_while_tools_keep_working(migrated_database, credentials):
    """Model endpoint configured but unreachable (the VM is stopped): what the client sees."""
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        assistant_model_base_url=f"http://127.0.0.1:{closed_port()}",
        assistant_model_backend="ollama",
        assistant_model_connect_timeout_seconds=1.0,
    )
    with TestClient(create_app(settings)) as client:
        alice = credentials[0]
        insert(client, alice, days=3)
        asked = client.post(
            "/v1/assistant/ask",
            headers=alice,
            json={"question": "How many steps on 2026-08-20?", "timezone": "UTC"},
        )
        # The application answers, with an explicit status, instead of failing the request.
        assert asked.status_code == 200, asked.text
        body = asked.json()
        assert body["status"] == "model_error"
        assert body["answer"] == MODEL_UNAVAILABLE
        assert body["tool_calls"] == [] and body["cards"] == []
        # Readiness is about the database, and the deterministic tools do not need the model.
        assert client.get("/health/ready").status_code == 200
        summary = client.get(
            "/v1/tools/daily-summary",
            params={"metric": "steps", "timezone": "UTC", "start_date": DAY, "end_date": DAY},
            headers=alice,
        )
        assert summary.status_code == 200, summary.text
        assert {p["provider"] for p in summary.json()["providers"]} == {
            "healthkit",
            "google_health",
        }


def test_upload_tools_reconcile_and_ask_in_one_flow(migrated_database, credentials, tmp_path):
    """The primary user flow end to end, with the assistant's card matching the tool's answer."""
    pytest.importorskip("torch")
    write_checkpoint(tmp_path)
    model = ScriptedChatModel(
        [
            decision(intent="device_reconciliation", metrics=["steps"], window={"phrase": DAY}),
            ModelTurn(tool_calls=[call("reconcile_devices", metric="steps", date=DAY)]),
            ModelTurn(tool_calls=[call("state_findings", findings=[f"value_on_date e1 {DAY}"])]),
        ]
    )
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        reconcile_model_dir=str(tmp_path),
        assistant_allow_today_override=True,
    )
    with TestClient(create_app(settings, chat_model=model)) as client:
        alice = credentials[0]
        # 1. Upload: 14 paired days; replaying the same batch inserts nothing (replay-safe).
        batch = paired_batch(14)
        first = client.post("/v1/observations/batch", headers=alice, json=batch)
        assert first.json() == {"received": 28, "inserted": 28, "duplicates": 0}
        replay = client.post("/v1/observations/batch", headers=alice, json=batch)
        assert replay.json() == {"received": 28, "inserted": 0, "duplicates": 28}
        page = client.get("/v1/observations", params={"limit": 200}, headers=alice).json()
        assert len(page["items"]) == 28 and page["next_offset"] is None
        # 2. Deterministic tools over the uploaded history.
        availability = client.get(
            "/v1/tools/availability",
            params={"timezone": "UTC", "start_date": "2026-08-07", "end_date": DAY},
            headers=alice,
        )
        assert availability.status_code == 200, availability.text
        summary = client.get(
            "/v1/tools/daily-summary",
            params={
                "metric": "steps",
                "timezone": "UTC",
                "start_date": "2026-08-07",
                "end_date": DAY,
            },
            headers=alice,
        ).json()
        assert all(len(p["days"]) == 14 for p in summary["providers"])
        # 3. The model estimate for the last day.
        tool = client.get("/v1/tools/reconcile", params=RECONCILE, headers=alice).json()
        assert tool["q50"] is not None and tool["model_version"] == "fixture"
        # 4. The assistant: router -> reconcile_devices -> verified claim -> card.
        asked = client.post(
            "/v1/assistant/ask",
            headers=alice,
            # The metric must be grounded in the user's own words (routing.grounded_metric);
            # a router proposal alone is not confirmation, so "steps" is said explicitly.
            json={
                "question": "Which device is closer on my steps on 2026-08-20?",
                "timezone": "UTC",
                "today": "2026-08-21",
            },
        )
        assert asked.status_code == 200, asked.text
        answer = asked.json()
        assert answer["status"] == "answered" and answer["explanation_status"] == "verified"
        assert "reconcile_devices" in [c["name"] for c in answer["tool_calls"]]
        card = next(c for c in answer["cards"] if c["kind"] == "reconciliation")
        # The card carries the same estimate, artifact and warnings the tool endpoint returned.
        assert card["reconciliation"]["q50"] == tool["q50"]
        assert card["reconciliation"]["artifact_sha256"] == tool["artifact_sha256"]
        assert card["warnings"] == tool["warnings"]
        assert card["metric"] == "steps" and card["start_date"] == DAY
