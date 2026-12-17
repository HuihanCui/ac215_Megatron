"""Deep Agents conditional analysis: tool contract, decisions and its evaluation bank."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from conftest import live_model, live_model_settings
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from test_assistant import call

from healthops.assistant import conditional
from healthops.assistant.model import ModelTurn, ScriptedChatModel
from healthops.config import Settings
from healthops.main import create_app
from healthops.schemas import Metric

QUESTION = (
    "Was my resting heart rate lower from 2026-10-08 to 2026-10-14 compared with "
    "2026-10-01 to 2026-10-07? If so, check its relationship with heart rate."
)


def agent(model):
    """Stand-in for the adapter-built LangChain model that the analysis agent runs on."""

    async def build(adapter, *, max_tokens):
        return model

    return build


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
    monkeypatch.setattr(conditional, "agent_model", agent(EvidenceModel(responses=[])))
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


USAGE = dict(input_tokens=100, output_tokens=5, total_tokens=105)


class PolicyModel(FakeMessagesListChatModel):
    """Stand-in for Gemini: a fixed policy decides the next tool calls from tool results."""

    policy: object = None
    seen_tools: list = []

    def bind_tools(self, tools, **kwargs):
        self.seen_tools.append(sorted(t.name for t in tools))
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        results = [m for m in messages if isinstance(m, ToolMessage)]
        calls = self.policy(results)
        if calls is None:
            ids = set()
            for result in results:
                try:
                    rows = json.loads(result.content)
                except ValueError:
                    continue
                for row in rows if isinstance(rows, list) else []:
                    ids.update(row.get("evidence_ids", []))
                    if row.get("evidence_id"):
                        ids.add(row["evidence_id"])
            message = AIMessage(content=json.dumps(sorted(ids)), usage_metadata=USAGE)
        else:
            message = AIMessage(
                content="",
                tool_calls=[
                    dict(name=name, args=args, id=f"{name}-{len(results)}-{index}")
                    for index, (name, args) in enumerate(calls)
                ],
                usage_metadata=USAGE,
            )
        return ChatResult(generations=[ChatGeneration(message=message)])


TWO_FOLLOW_UPS = (
    "Was my resting heart rate higher from 2026-10-08 to 2026-10-14 than from 2026-10-01 "
    "to 2026-10-07? If so, check how it related to heart rate and to HRV SDNN."
)


def run_policy(migrated_database, credentials, record, monkeypatch, policy, question, metrics):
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
                        metrics=metrics,
                        time_phrase="2026-10-08 to 2026-10-14",
                        baseline_phrase="2026-10-01 to 2026-10-07",
                        condition_metric="resting_heart_rate",
                        condition_direction="higher",
                        language="en",
                        reason="none",
                    )
                ]
            ),
        ],
        name="google/gemini-3.5-flash-lite",
    )
    model = PolicyModel(responses=[], policy=policy, seen_tools=[])
    monkeypatch.setattr(conditional, "agent_model", agent(model))
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        assistant_model_backend="vertex",
        vertex_project="local",
    )
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    with TestClient(create_app(settings, chat_model=router)) as client:
        batch = []
        # Apple Health's resting heart rate rises in the second week; Google Health's falls.
        for provider, base, current in (("healthkit", 50, 60), ("google_health", 70, 60)):
            for day in (1, 2, 3, 8, 9, 10):
                for metric in ("resting_heart_rate", "heart_rate", "hrv_sdnn"):
                    value = {"resting_heart_rate": base if day < 8 else current + day % 3}.get(
                        metric, 40 + day if metric == "hrv_sdnn" else 70 + day
                    )
                    timestamp = f"2026-10-{day:02d}T12:00:00Z"
                    batch.append(
                        dict(
                            record,
                            provider=provider,
                            metric=metric,
                            unit="ms" if metric == "hrv_sdnn" else "bpm",
                            value=value,
                            source_record_id=f"{provider}-{day}-{metric}",
                            started_at=timestamp,
                            ended_at=timestamp,
                        )
                    )
        client.post(
            "/v1/observations/batch", headers=headers, json={"observations": batch}
        ).raise_for_status()
        response = client.post(
            "/v1/assistant/ask", headers=headers, json={"question": question, "timezone": "UTC"}
        ).json()
    return response, model


def test_agent_pairs_each_follow_up_only_for_the_qualifying_source(
    migrated_database, credentials, record, monkeypatch
):
    def policy(results):
        names = [r.name for r in results]
        if not names:
            return [("period_comparison", {})]
        if names == ["period_comparison"]:
            met = any(row["met_trigger"] for row in json.loads(results[0].content))
            # Two independent follow-ups in one turn.
            return (
                [
                    ("paired_records", {"metric": "heart_rate"}),
                    ("paired_records", {"metric": "hrv_sdnn"}),
                ]
                if met
                else None
            )
        return None

    response, model = run_policy(
        migrated_database,
        credentials,
        record,
        monkeypatch,
        policy,
        TWO_FOLLOW_UPS,
        ["resting_heart_rate", "heart_rate", "hrv_sdnn"],
    )
    analysis = response["paired_analysis"]
    assert model.seen_tools[0] == ["paired_records", "period_comparison"]
    assert analysis["agent_status"] == "completed"
    assert analysis["follow_up_metrics"] == ["heart_rate", "hrv_sdnn"]
    assert [s["metric"] for s in analysis["steps"]] == [
        "resting_heart_rate",
        "heart_rate",
        "hrv_sdnn",
    ]
    # Only Apple Health met the trigger, and only trigger-follow-up pairs are described.
    assert {s["provider"] for s in analysis["series"]} == {"healthkit"}
    assert {frozenset((s["x_metric"], s["y_metric"])) for s in analysis["series"]} == {
        frozenset(("resting_heart_rate", "heart_rate")),
        frozenset(("resting_heart_rate", "hrv_sdnn")),
    }
    assert analysis["citation_status"] == "matched"
    assert response["status"] == "answered"
    assert response["completion_status"] == "complete"
    # Three agent turns: the comparison, both associations together, the final evidence IDs.
    (agent,) = [s for s in response["timing"]["spans"] if s["stage"] == "conditional_agent"]
    assert (agent["prompt_tokens"], agent["completion_tokens"]) == (300, 15)
    turns = [s for s in response["timing"]["spans"] if s["stage"] == "conditional_model"]
    assert len(turns) == 3
    assert all(turn["outcome"] == "ok" for turn in turns)
    assert all(turn.get("prompt_tokens") is turn.get("completion_tokens") is None for turn in turns)


def test_tool_refuses_an_association_before_the_comparison(
    migrated_database, credentials, record, monkeypatch
):
    replies = []

    def policy(results):
        replies[:] = [r.content for r in results]
        names = [r.name for r in results]
        if not names:
            return [("paired_records", {})]
        if names == ["paired_records"]:
            return [("period_comparison", {})]
        if names == ["paired_records", "period_comparison"]:
            return [("paired_records", {})]
        return None

    response, _ = run_policy(
        migrated_database,
        credentials,
        record,
        monkeypatch,
        policy,
        QUESTION.replace("lower", "higher"),
        ["resting_heart_rate", "heart_rate"],
    )
    analysis = response["paired_analysis"]
    assert replies[0] == "Call period_comparison first."
    assert analysis["operations"] == ["period_comparison", "paired_records"]
    assert response["completion_status"] == "complete"


def test_skipped_follow_up_is_reported_as_partial(
    migrated_database, credentials, record, monkeypatch
):
    def policy(results):
        names = [r.name for r in results]
        if not names:
            return [("period_comparison", {})]
        if names == ["period_comparison"]:
            return [("paired_records", {"metric": "heart_rate"})]
        return None

    response, _ = run_policy(
        migrated_database,
        credentials,
        record,
        monkeypatch,
        policy,
        TWO_FOLLOW_UPS,
        ["resting_heart_rate", "heart_rate", "hrv_sdnn"],
    )
    analysis = response["paired_analysis"]
    assert analysis["agent_status"] == "partial"
    assert "The association with hrv sdnn was not completed." in response["answer"]
    assert response["completion_status"] == "incomplete"


def test_unknown_follow_up_metric_is_refused(migrated_database, credentials, record, monkeypatch):
    replies = []

    def policy(results):
        replies[:] = [r.content for r in results]
        names = [r.name for r in results]
        if not names:
            return [("period_comparison", {})]
        if names == ["period_comparison"]:
            return [("paired_records", {"metric": "steps"})]
        return None

    response, _ = run_policy(
        migrated_database,
        credentials,
        record,
        monkeypatch,
        policy,
        TWO_FOLLOW_UPS,
        ["resting_heart_rate", "heart_rate", "hrv_sdnn"],
    )
    assert replies[-1] == "Choose metric from: heart_rate, hrv_sdnn"
    assert response["paired_analysis"]["operations"] == ["period_comparison"]
    assert response["paired_analysis"]["agent_status"] == "partial"


# Conditional-analysis bank: the only evaluation cases that exercise the Deep Agents path.
BANK = [
    json.loads(line)
    for line in (Path(__file__).parents[1] / "eval/conditional_analysis.synthetic.jsonl")
    .read_text()
    .splitlines()
]


def bank_readings(case):
    """Baseline value on every baseline day, current values in order on the current days."""
    from test_journal_banks_live import reading

    expected = case["expected"]
    rows = []
    for series in case["fixture"]:
        metric = Metric(series["metric"])
        for window, values in (("baseline", series["baseline"]), ("window", series["current"])):
            if values is None:
                continue
            start, end = (date.fromisoformat(d) for d in expected[window])
            days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
            values = values if isinstance(values, list) else [values] * len(days)
            rows += [reading(series["provider"], metric, d, v) for d, v in zip(days, values)]
    return rows


def score(case, answer):
    """Problems with one answer; an empty list is a pass."""
    expected = case["expected"]
    problems = []
    spec = answer.get("request_spec") or {}
    if answer["status"] != expected["status"]:
        problems.append(f"status {answer['status']}")
    if (spec.get("condition_metric"), spec.get("condition_direction")) != (
        expected["condition_metric"],
        expected["condition_direction"],
    ):
        problems.append("trigger not recognized")
    if set(spec.get("metrics", [])) != {
        expected["condition_metric"],
        *expected["follow_up_metrics"],
    }:
        problems.append(f"metrics {spec.get('metrics')}")
    for key, field in (("window", "window"), ("baseline", "baseline")):
        start, end = expected[key]
        if spec.get(field) != dict(start_date=start, end_date=end):
            problems.append(f"{key} {spec.get(field)}")
    analysis = answer.get("paired_analysis") or {}
    if analysis.get("agent_status") != "completed":
        problems.append(f"agent {analysis.get('agent_status')}")
    steps = analysis.get("steps") or []
    if not steps or steps[0]["operation"] != "period_comparison":
        problems.append("trigger not checked first")
    paired = sorted(s["metric"] for s in steps if s["operation"] == "paired_records")
    if paired != (sorted(expected["follow_up_metrics"]) if expected["qualifying_sources"] else []):
        problems.append(f"associations {paired}")
    if {s["provider"] for s in analysis.get("series", [])} != set(expected["qualifying_sources"]):
        problems.append("associations outside the qualifying sources")
    if answer["completion_status"] != "complete":
        problems.append("incomplete")
    if expected["public_reference"] and (answer.get("public_reference") or {}).get("status") != (
        "used"
    ):
        problems.append("public reference missing")
    return problems


def ask_bank_case(client, engine, headers, case, post):
    from test_journal_banks_live import seed

    seed(client, engine, headers, bank_readings(case), [])
    response = post(
        client,
        headers,
        dict(question=case["question"], timezone=case["timezone"], today=case["today"]),
    )
    response.raise_for_status()
    return response.json()


@pytest.mark.parametrize("case", BANK, ids=[c["id"] for c in BANK])
def test_bank_fixtures_with_a_scripted_agent(
    case, migrated_database, credentials, engine, monkeypatch
):
    """An agent that follows the tool contract passes every case; checks fixtures and scorer."""
    expected = case["expected"]

    def ideal(results):
        names = [r.name for r in results]
        if "period_comparison" not in names:
            calls = [("period_comparison", {})]
            return calls + [("public_reference", {})] * expected["public_reference"]
        rows = json.loads(next(r for r in results if r.name == "period_comparison").content)
        if any(row["met_trigger"] for row in rows) and "paired_records" not in names:
            return [("paired_records", {"metric": m}) for m in expected["follow_up_metrics"]]
        return None

    router = ScriptedChatModel(
        [
            ModelTurn(
                tool_calls=[
                    call(
                        "classify_journal_turn",
                        intent="other",
                        language=case["language"],
                        events=[],
                    )
                ]
            ),
            ModelTurn(
                tool_calls=[
                    call(
                        "route_request",
                        decision="ready",
                        task="comparison",
                        metrics=[expected["condition_metric"], *expected["follow_up_metrics"]],
                        condition_metric=expected["condition_metric"],
                        condition_direction=expected["condition_direction"],
                        language=case["language"],
                        reason="none",
                        public_kind="definition",
                        **case["router"],
                    )
                ]
            ),
        ],
        name="google/gemini-3.5-flash-lite",
    )
    from healthops.assistant import public_knowledge

    async def lookup(topic, kind):
        return dict(kind=kind, status="used", title=topic, excerpt="Synthetic.", url="https://x")

    monkeypatch.setattr(public_knowledge, "lookup", lookup)
    model = PolicyModel(responses=[], policy=ideal, seen_tools=[])
    monkeypatch.setattr(conditional, "agent_model", agent(model))
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        assistant_model_backend="vertex",
        vertex_project="local",
        assistant_allow_today_override=True,
    )
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}

    def post(client, headers, payload):
        return client.post("/v1/assistant/ask", headers=headers, json=payload)

    with TestClient(create_app(settings, chat_model=router)) as client:
        answer = ask_bank_case(client, engine, headers, case, post)
    assert score(case, answer) == []


@live_model
@pytest.mark.parametrize("case", BANK, ids=[c["id"] for c in BANK])
def test_live_conditional_case(case, migrated_database, credentials, engine, live_eval):
    live_eval.case(case["id"], "conditional_analysis")
    settings = Settings(
        database_url=migrated_database,
        environment="local",
        data_mode="synthetic",
        **live_model_settings(),
        assistant_allow_today_override=True,
    )
    headers = credentials[0] | {"X-HealthOps-Data-Kind": "synthetic"}
    with TestClient(create_app(settings)) as client:
        answer = ask_bank_case(client, engine, headers, case, live_eval.ask)
    assert score(case, answer) == [], answer["answer"]
