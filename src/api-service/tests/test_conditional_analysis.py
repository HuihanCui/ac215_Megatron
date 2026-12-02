"""Same authenticated question and windows, different synthetic baseline evidence."""

import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from test_assistant import call

from healthops.assistant import conditional
from healthops.assistant.model import ModelTurn, ScriptedChatModel
from healthops.config import Settings
from healthops.main import create_app

QUESTION = (
    "Was my resting heart rate lower from 2026-10-08 to 2026-10-14 compared with "
    "2026-10-01 to 2026-10-07? If so, check its relationship with heart rate."
)


class EvidenceModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        assert {t.name for t in tools} == {"period_comparison", "paired_records"}
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        last = messages[-1]
        name = None
        if not isinstance(last, ToolMessage):
            name = "period_comparison"
        elif last.name == "period_comparison" and any(
            c["direction"] == "lower" for c in json.loads(last.content)
        ):
            name = "paired_records"
        message = AIMessage(
            content="done", tool_calls=[dict(name=name, args={}, id=name)] if name else []
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


@pytest.mark.parametrize("baseline,follow_up", [(80, True), (50, False), (None, False)])
def test_conditional_question(
    migrated_database, credentials, record, monkeypatch, baseline, follow_up
):
    router = ScriptedChatModel(
        [
            ModelTurn(
                tool_calls=[call("classify_journal_turn", intent="other", language="en", events=[])]
            ),
            ModelTurn(
                tool_calls=[
                    call(
                        "route_request",
                        decision="ready",
                        task="comparison",
                        metrics=["resting_heart_rate", "heart_rate"],
                        time_phrase="2026-10-08 to 2026-10-14",
                        baseline_phrase="2026-10-01 to 2026-10-07",
                        condition_metric="resting_heart_rate",
                        condition_direction="lower",
                        language="en",
                        reason="none",
                    )
                ]
            ),
        ],
        name="google/gemini-3.5-flash-lite",
    )
    monkeypatch.setattr(
        conditional, "ChatGoogleGenerativeAI", lambda **kw: EvidenceModel(responses=[])
    )
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        assistant_model_backend="vertex",
        vertex_project="local",
    )
    with TestClient(create_app(settings, chat_model=router)) as client:
        batch = []
        for day in (1, 2, 3, 8, 9, 10):
            if day < 8 and baseline is None:
                continue
            for metric in ("resting_heart_rate", "heart_rate"):
                value = baseline if day < 8 else 60 + day % 3
                timestamp = f"2026-10-{day:02d}T12:00:00Z"
                batch.append(
                    dict(
                        record,
                        metric=metric,
                        value=value,
                        source_record_id=f"{day}-{metric}",
                        started_at=timestamp,
                        ended_at=timestamp,
                    )
                )
        assert (
            client.post(
                "/v1/observations/batch",
                headers=credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"},
                json={"observations": batch},
            ).status_code
            == 200
        )
        response = client.post(
            "/v1/assistant/ask",
            headers=credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"},
            json={"question": QUESTION, "timezone": "UTC"},
        ).json()
    analysis = response["paired_analysis"]
    assert analysis["agent_status"] == "completed"
    assert analysis["operations"] == ["period_comparison"] + (
        ["paired_records"] if follow_up else []
    )
    if follow_up:
        assert len(analysis["series"][0]["points"]) == 3
        assert analysis["series"][0]["r"] == 1
    else:
        assert analysis["series"] == []
    assert response["status"] == ("insufficient_data" if baseline is None else "answered")
    assert response["completion_status"] == "complete"
