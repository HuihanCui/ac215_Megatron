"""Synthetic multi-turn protocol tests; scripted routing is not a model-quality score."""

import asyncio
import copy
from datetime import date
from uuid import uuid4

import pytest
from test_assistant import USER, FakeToolbox, call

from healthops.assistant.contracts import AskRequest
from healthops.assistant.conversations import ConversationConflict, ConversationStore
from healthops.assistant.model import ModelTurn, ScriptedChatModel
from healthops.assistant.orchestrator import Assistant, AssistantSettings
from healthops.assistant.routed import RoutedAssistant
from healthops.assistant.routing import WindowProposal, resolve_window, route
from healthops.assistant.time_semantics import resolve


class MemoryStore:
    """Protocol double. SQL owner/CAS behavior is tested separately with PostgreSQL."""

    def __init__(self):
        self.rows = {}

    def load(self, cid, user, version):
        owner, v, pending, payload = self.rows[cid]
        if (owner, v, pending) != (user, version, True):
            raise ConversationConflict()
        return copy.deepcopy(payload)

    def save(self, cid, user, version, payload, pending):
        if cid:
            self.load(cid, user, version)
        elif not pending:
            return None, None
        else:
            cid, version = uuid4(), 0
        self.rows[cid] = (user, version + 1, pending, copy.deepcopy(payload))
        return (cid, version + 1) if pending else (None, None)


def decision(route="ready", **kwargs):
    return ModelTurn(
        tool_calls=[
            call(
                "route_request",
                decision=route,
                task=kwargs.get("intent", "summary"),
                metrics=kwargs.get("metrics", []),
                time_phrase=(kwargs.get("window") or {}).get("phrase", ""),
                baseline_phrase=(kwargs.get("baseline") or {}).get("phrase", ""),
                language=kwargs.get("language", "en"),
                reason=kwargs.get("reason", "out_of_scope" if route == "unsupported" else "none"),
            )
        ]
    )


def app(turns, store=None):
    model = ScriptedChatModel(turns)
    tools = FakeToolbox({})
    core = Assistant(model, tools, AssistantSettings(allow_today_override=True))
    return RoutedAssistant(core, store or MemoryStore()), model, tools


def request(question, response=None, **kwargs):
    return AskRequest(
        question=question,
        timezone="UTC",
        today=date(2026, 8, 10),
        conversation_id=response.conversation_id if response else None,
        conversation_version=response.conversation_version if response else None,
        **kwargs,
    )


def test_clarify_then_resume_through_new_instance():
    async def scenario():
        store = MemoryStore()
        first, _, tools = app([decision("needs_clarification")], store)
        pending = await first.ask(request("How have I been doing recently?"), USER)
        assert pending.status == "needs_clarification"
        assert pending.request_spec["unresolved_fields"] == ["metrics", "time_range"]
        assert not tools.calls and pending.conversation_id
        second, model, _ = app(
            [
                decision(
                    metrics=["sleep_duration"], window={"phrase": "7 days", "kind": "past_7_days"}
                ),
                ModelTurn(
                    tool_calls=[
                        call("decline_request", category="out_of_scope", detail="test exit")
                    ]
                ),
            ],
            store,
        )
        result = await second.ask(request("7 days, sleep duration only", pending), USER)
        assert result.routing_status == "ready" and result.conversation_id is None
        assert result.request_spec["window"] == {
            "start_date": "2026-08-04",
            "end_date": "2026-08-10",
        }
        assert "How have I been doing recently?" in str(model.requests[0])
        assert "confirmed_request" in str(model.requests[1])
        assert str(USER) not in str(model.requests)
        with pytest.raises(ConversationConflict):
            await second.ask(request("7 days", pending), USER)

    asyncio.run(scenario())


def test_model_cannot_turn_recently_into_seven_days():
    async def scenario():
        routed, _, tools = app(
            [decision(metrics=["steps"], window={"phrase": "recently", "kind": "past_7_days"})]
        )
        result = await routed.ask(request("My steps recently?"), USER)
        assert result.routing_status == "needs_clarification"
        assert result.request_spec["window"] is None and not tools.calls

    asyncio.run(scenario())


def test_suggested_options_are_not_user_confirmation():
    s = resolve("UTC", date(2026, 8, 10))
    assert (
        resolve_window(
            WindowProposal(phrase="7 days", kind="past_7_days"), ["recently", "yes"], s, 93
        )
        is None
    )


@pytest.mark.parametrize("kind,phrase", [("explicit", "2026-08-09"), ("yesterday", "yesterday")])
def test_dates_are_grounded_and_resolved(kind, phrase):
    w = WindowProposal(
        kind=kind, phrase=phrase, start_date=date(2026, 8, 9), end_date=date(2026, 8, 9)
    )
    result = resolve_window(w, [phrase], resolve("UTC", date(2026, 8, 10)), 93)
    assert str(result.start_date) == "2026-08-09"


def test_unsupported_and_malformed_router_never_execute_tools():
    async def scenario():
        routed, _, tools = app([decision("unsupported", reason="medical_advice")])
        result = await routed.ask(request("Diagnose my illness"), USER)
        assert result.status == "refused" and not tools.calls
        routed, _, tools = app([ModelTurn(text="just trust me")])
        result = await routed.ask(request("My steps yesterday?"), USER)
        assert result.status == "model_error" and not tools.calls

    asyncio.run(scenario())


def test_partial_reply_and_round_limit():
    async def scenario():
        routed, _, tools = app([decision("needs_clarification") for _ in range(4)])
        response = None
        for _ in range(4):
            response = await routed.ask(request("not sure", response), USER)
        assert response.conversation_id is None
        assert "limit" in response.answer and not tools.calls

    asyncio.run(scenario())


def test_foreign_owner_scope_change_and_cancel():
    async def scenario():
        routed, model, _ = app([decision("needs_clarification")])
        pending = await routed.ask(request("recently?"), USER)
        with pytest.raises(ConversationConflict):
            await routed.ask(request("7 days", pending), uuid4())
        with pytest.raises(ConversationConflict):
            await routed.ask(request("7 days", pending, provider="healthkit"), USER)
        cancelled = await routed.ask(request("cancel", pending, cancel=True), USER)
        assert cancelled.routing_status == "cancelled"
        assert len(model.requests) == 1

    asyncio.run(scenario())


def test_changed_request_replaces_old_scope():
    async def scenario():
        routed, _, _ = app(
            [
                decision("needs_clarification", metrics=["sleep_duration"]),
                decision(metrics=["steps"], window={"phrase": "yesterday", "kind": "yesterday"}),
                ModelTurn(
                    tool_calls=[
                        call("decline_request", category="out_of_scope", detail="test exit")
                    ]
                ),
            ]
        )
        pending = await routed.ask(request("Sleep recently?"), USER)
        result = await routed.ask(request("Instead show steps yesterday", pending), USER)
        assert result.request_spec["metrics"] == ["steps"]
        assert result.request_spec["window"]["start_date"] == "2026-08-09"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "task,baseline,expected,missing",
    [
        ("summary", "", "ready", []),
        ("comparison", "", "needs_clarification", ["baseline"]),
        ("comparison", "2026-11-11 to 2026-11-17", "ready", []),
        ("comparison", "2026-11-17 to 2026-11-19", "needs_clarification", ["baseline"]),
    ],
)
def test_single_window_summary_and_between_window_comparison_contract(
    task, baseline, expected, missing
):
    # The live router selects the intent. This test covers server validation after that decision,
    # particularly that fixing trends must not invent a baseline for an actual comparison.
    question = "How did my resting heart rate change from 2026-11-18 to 2026-11-24?"
    if task == "comparison":
        question = "Compare my resting heart rate from 2026-11-18 to 2026-11-24 against "
        question += baseline or "an earlier period."
    model = ScriptedChatModel(
        [
            decision(
                intent=task,
                metrics=["resting_heart_rate"],
                window={"phrase": "2026-11-18 to 2026-11-24"},
                baseline={"phrase": baseline},
            )
        ]
    )
    status, spec, _ = asyncio.run(
        route(model, [{"role": "user", "content": question}], resolve("UTC", date(2026, 11, 25)))
    )
    assert status == expected
    assert spec.intent == task
    assert spec.unresolved_fields == missing
    assert spec.window.start_date == date(2026, 11, 18)
    assert spec.window.end_date == date(2026, 11, 24)
    if task == "summary":
        assert spec.baseline is None


def test_sql_store_owner_version_expiry_and_recreation(engine):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy.orm import sessionmaker

    from healthops.models import AssistantConversationState, User

    factory = sessionmaker(engine)
    with factory.begin() as session:
        user = User(display_name="synthetic-router")
        session.add(user)
        session.flush()
        owner = user.id
    store = ConversationStore(factory)
    cid, version = store.save(None, owner, None, {"test": "synthetic"}, True)
    assert ConversationStore(factory).load(cid, owner, version) == {"test": "synthetic"}
    with pytest.raises(ConversationConflict):
        store.load(cid, uuid4(), version)
    store.save(cid, owner, version, {}, True)
    with pytest.raises(ConversationConflict):
        store.save(cid, owner, version, {}, False)
    with factory.begin() as session:
        row = session.get(AssistantConversationState, cid)
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(ConversationConflict):
        store.load(cid, owner, version + 1)


def test_resume_freezes_original_reference_date():
    async def scenario():
        routed, _, _ = app(
            [
                decision("needs_clarification", metrics=["steps"]),
                decision(metrics=["steps"], window={"phrase": "yesterday", "kind": "yesterday"}),
                ModelTurn(
                    tool_calls=[
                        call("decline_request", category="out_of_scope", detail="test exit")
                    ]
                ),
            ]
        )
        pending = await routed.ask(request("Steps recently?"), USER)
        followup = request("yesterday", pending).model_copy(update={"today": None})
        result = await routed.ask(followup, USER)
        assert result.time_semantics.today == date(2026, 8, 10)
        assert result.request_spec["window"]["end_date"] == "2026-08-09"

    asyncio.run(scenario())


def test_sql_compare_and_swap_allows_only_one_consumer(engine):
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy.orm import sessionmaker

    from healthops.models import User

    factory = sessionmaker(engine)
    with factory.begin() as session:
        user = User(display_name="synthetic-concurrent-router")
        session.add(user)
        session.flush()
        owner = user.id
    store = ConversationStore(factory)
    cid, version = store.save(None, owner, None, {}, True)

    def consume():
        try:
            store.save(cid, owner, version, {}, False)
            return "accepted"
        except ConversationConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: consume(), range(2)))
    assert sorted(outcomes) == ["accepted", "conflict"]


def test_guessed_metrics_and_numeric_substrings_require_clarification():
    async def scenario():
        routed, _, tools = app(
            [decision(metrics=["steps"], window={"phrase": "7 days", "kind": "past_7_days"})]
        )
        result = await routed.ask(request("How am I doing over 17 days?"), USER)
        assert result.request_spec["unresolved_fields"] == ["metrics", "time_range"]
        assert not tools.calls

    asyncio.run(scenario())


def test_flat_schema_is_complete_and_has_no_references():
    import json

    from healthops.assistant.routing import router_tool_schema

    schema = router_tool_schema()["function"]["parameters"]
    assert set(schema["required"]) == {
        "decision",
        "task",
        "metrics",
        "time_phrase",
        "baseline_phrase",
        "language",
        "reason",
    }
    assert "$ref" not in json.dumps(schema) and "$defs" not in json.dumps(schema)
    assert schema["properties"]["metrics"]["items"]["enum"]
    assert schema["additionalProperties"] is False


@pytest.mark.parametrize(
    "phrase,start,end",
    [
        ("2026-09-02", "2026-09-02", "2026-09-02"),
        ("2026-09-02 through 2026-09-04", "2026-09-02", "2026-09-04"),
        ("past 15 days", "2026-07-27", "2026-08-10"),
    ],
)
def test_flat_quotes_resolve_without_model_date_arithmetic(phrase, start, end):
    from healthops.assistant.routing import quoted_window

    result = resolve_window(quoted_window(phrase), [phrase], resolve("UTC", date(2026, 8, 10)), 93)
    assert str(result.start_date) == start and str(result.end_date) == end


@pytest.mark.parametrize("phrase", ["recently", "usual", "2026-02-30", "2026-09-02 or 2026-09-04"])
def test_ambiguous_or_invalid_flat_dates_remain_unresolved(phrase):
    from healthops.assistant.routing import quoted_window

    assert quoted_window(phrase) is None


def test_missing_decision_and_task_confusion_remain_errors():
    from healthops.assistant.routing import RouterArguments

    payload = {
        "decision": "ready",
        "task": "summary",
        "metrics": ["steps"],
        "time_phrase": "yesterday",
        "baseline_phrase": "",
        "language": "en",
        "reason": "none",
    }
    with pytest.raises(ValueError):
        RouterArguments.model_validate({k: v for k, v in payload.items() if k != "decision"})
    with pytest.raises(ValueError):
        RouterArguments.model_validate(payload | {"task": "unsupported"})
    with pytest.raises(ValueError):
        RouterArguments.model_validate(payload | {"decision": "unsupported"})


def test_prompt_examples_are_complete_valid_and_not_user_scope():
    import json
    import re

    from healthops.assistant.routing import ROUTER_PROMPT, RouterArguments

    examples = re.findall(r"route_request\((\{.*?\})\)", ROUTER_PROMPT, re.DOTALL)
    assert len(examples) >= 8
    for value in examples:
        RouterArguments.model_validate(json.loads(value))
    # A date appearing only in a system example is never consent from the user.
    from healthops.assistant.routing import quoted_window

    assert (
        resolve_window(
            quoted_window("2026-09-02"), ["recently"], resolve("UTC", date(2026, 8, 10)), 93
        )
        is None
    )


@pytest.mark.parametrize("phrase", ["The past 7 days", "The past 7 days.", "the past 7 days?!"])
def test_surface_time_variants_preserve_original_grounding(phrase):
    from healthops.assistant.routing import quoted_window

    proposal = quoted_window(phrase)
    assert proposal.phrase == phrase
    semantics = resolve("UTC", date(2026, 8, 10))
    result = resolve_window(proposal, [phrase], semantics, 93)
    assert result.start_date == date(2026, 8, 4)
    assert result.end_date == date(2026, 8, 10)
    # Neither prompt examples nor assistant suggestions establish user scope.
    assert resolve_window(proposal, ["How are my steps recently?"], semantics, 93) is None
    # Do not ground a phrase the model expanded with extra words.
    assert resolve_window(proposal, ["past 7 days"], semantics, 93) is None


@pytest.mark.parametrize(
    "phrase",
    ["The recently.", "The usual!", "not the past 7 days", "past 7 days or 30 days", "2026-02-30."],
)
def test_surface_normalization_does_not_guess_or_extract_ambiguous_ranges(phrase):
    from healthops.assistant.routing import quoted_window

    assert quoted_window(phrase) is None


def test_article_in_confirmed_reply_resumes_rather_than_repeating_clarification():
    async def scenario():
        store = MemoryStore()
        first, _, _ = app([decision("needs_clarification", metrics=["steps"])], store)
        pending = await first.ask(request("How are my steps lately?"), USER)
        resumed, _, _ = app(
            [
                decision(metrics=["steps"], window={"phrase": "The past 7 days"}),
                ModelTurn(
                    tool_calls=[
                        call("decline_request", category="out_of_scope", detail="test exit")
                    ]
                ),
            ],
            store,
        )
        result = await resumed.ask(request("The past 7 days.", pending), USER)
        assert result.routing_status == "ready"
        assert result.request_spec["window"] == {
            "start_date": "2026-08-04",
            "end_date": "2026-08-10",
        }
        assert result.conversation_id is None
        with pytest.raises(ConversationConflict):
            store.load(pending.conversation_id, USER, pending.conversation_version)

    asyncio.run(scenario())


def test_connection_failure_is_reported_as_availability_not_question_interpretation():
    import httpx

    from healthops.assistant.model import MODEL_UNAVAILABLE, OllamaChatModel

    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ConnectTimeout("synthetic host offline", request=request)

    core = Assistant(
        OllamaChatModel(
            "http://model.test",
            "qwen3:8b",
            prompt_version="test",
            transport=httpx.MockTransport(handler),
        ),
        FakeToolbox({}),
        AssistantSettings(allow_today_override=True),
    )
    routed = RoutedAssistant(core, MemoryStore())
    response = asyncio.run(routed.ask(request("Show steps yesterday."), USER))
    assert response.status == "model_error" and response.answer == MODEL_UNAVAILABLE
    assert not response.cards and not response.tool_calls and len(calls) == 1
    direct = asyncio.run(core.ask(request("Show steps yesterday."), USER))
    assert direct.status == "model_error" and direct.answer == MODEL_UNAVAILABLE
    assert not direct.cards and len(calls) == 2


def test_fifteen_day_clarification_has_matching_executor_dates():
    from healthops.assistant.prompts import SYSTEM_PROMPT
    from healthops.assistant.time_semantics import describe

    async def scenario():
        first, _, _ = app([decision("needs_clarification")])
        pending = await first.ask(request("How have I been doing recently?"), USER)
        second, model, _ = app(
            [
                decision(
                    metrics=["heart_rate", "hrv_sdnn", "hrv_rmssd"],
                    window={"phrase": "past 15 days"},
                ),
                ModelTurn(
                    tool_calls=[
                        call("decline_request", category="out_of_scope", detail="scripted stop")
                    ]
                ),
            ],
            first.store,
        )
        result = await second.ask(
            request("heart_rate, hrv_sdnn, hrv_rmssd; past 15 days", pending), USER
        )
        assert result.routing_status == "ready"
        assert result.request_spec["window"] == {
            "start_date": "2026-07-27",
            "end_date": "2026-08-10",
        }
        executor_system = model.requests[1][0][0]["content"]
        assert "Past 15 days: 2026-07-27 to 2026-08-10" in executor_system
        assert "resolved ISO dates are authoritative" in executor_system

    asyncio.run(scenario())
    semantics = resolve("America/New_York", date(2026, 11, 5))
    assert "Past 15 days: 2026-10-22 to 2026-11-05" in describe(semantics)
    assert "past_15_days" in semantics.definitions
    assert "resolved ISO dates are authoritative" in SYSTEM_PROMPT


def test_confirmed_dialogue_preserves_unicode_for_tool_planning():
    question = "\u6210\u4eba\u7761\u7720\u6307\u5357"
    routed, model, _ = app(
        [
            decision(intent="reference", language="zh"),
            ModelTurn(
                tool_calls=[call("decline_request", category="out_of_scope", detail="test exit")]
            ),
        ]
    )
    asyncio.run(routed.ask(request(question), USER))
    # The planner receives the original question, not escaped Unicode code points.
    messages = model.requests[1][0]
    user_content = next(m["content"] for m in messages if m["role"] == "user")
    assert question in user_content
    assert "\\u6210" not in user_content


def test_inventory_of_named_readings_preserves_metric():
    model = ScriptedChatModel([decision(metrics=["steps"], window={"phrase": "yesterday"})])
    _, spec, _ = asyncio.run(
        route(
            model,
            [{"role": "user", "content": "Which step count readings are available for yesterday?"}],
            resolve("UTC", date(2026, 8, 10)),
        )
    )
    assert spec.intent == "availability"
    assert spec.metrics == ["steps"]


HEART_RATE_ES = "¿Cuál fue mi frecuencia cardíaca el 2026-12-01?"


def route_heart_rate(*proposals, question=HEART_RATE_ES, intent="summary"):
    """Route one question; each proposal is the metric list of one scripted router call."""
    model = ScriptedChatModel(
        [
            decision(intent=intent, metrics=m, window={"phrase": "2026-12-01"}, language="es")
            for m in proposals
        ]
    )
    outcome, spec, _ = asyncio.run(
        route(
            model,
            [{"role": "user", "content": question}],
            resolve("America/New_York", date(2026, 12, 2)),
            structured=True,
        )
    )
    return outcome, spec, len(model.requests)


@pytest.mark.parametrize("stray", ["resting_heart_rate", "exercise_duration", "sleep_duration"])
def test_one_stray_metric_beside_a_named_one_is_resampled(stray):
    # Observed live: the router occasionally adds one of these to a plain heart-rate question.
    outcome, spec, calls = route_heart_rate(["heart_rate", stray], ["heart_rate"])
    assert (outcome, spec.metrics, spec.unresolved_fields, calls) == (
        "ready",
        ["heart_rate"],
        [],
        2,
    )


def test_a_repeated_guess_or_a_failed_second_call_still_asks():
    repeated = route_heart_rate(["heart_rate", "steps"], ["heart_rate", "steps"])
    # The scripted model has no second turn, so the second call fails.
    failed = route_heart_rate(["heart_rate", "steps"])
    for outcome, spec, calls in (repeated, failed):
        assert outcome == "needs_clarification"
        assert spec.unresolved_fields == ["metrics"]
    assert (repeated[2], failed[2]) == (2, 2)


@pytest.mark.parametrize(
    ("question", "proposal", "intent", "outcome"),
    [
        # Every proposed metric is named: one call, answered.
        (
            "¿Cuál fue mi frecuencia cardíaca en reposo el 2026-12-01?",
            ["heart_rate", "resting_heart_rate"],
            "summary",
            "ready",
        ),
        # Nothing the user named survives: the existing clarification, no second call.
        (HEART_RATE_ES, ["resting_heart_rate"], "summary", "needs_clarification"),
        # Device reconciliation outside its metrics stays unsupported, no second call.
        (
            HEART_RATE_ES,
            ["heart_rate", "resting_heart_rate"],
            "device_reconciliation",
            "unsupported",
        ),
    ],
)
def test_router_is_called_once_unless_a_stray_metric_is_the_only_problem(
    question, proposal, intent, outcome
):
    result, _, calls = route_heart_rate(proposal, question=question, intent=intent)
    assert (result, calls) == (outcome, 1)


def test_mixed_read_keeps_journal_evidence_out_of_public_query(monkeypatch):
    from healthops.assistant import public_knowledge
    from healthops.assistant.journal_intake import JournalWithFollowup

    async def journal(_):
        return JournalWithFollowup(
            [], "Private meal note", "What is circadian rhythm?", "circadian rhythm", None
        )

    topics = []

    async def lookup(topic):
        topics.append(topic)
        return {"kind": "definition", "status": "unavailable"}

    monkeypatch.setattr(public_knowledge, "search_wikipedia", lookup)
    assistant, model, _ = app([decision(intent="reference")])
    result = asyncio.run(
        assistant.ask(
            request("Read my meals and explain circadian rhythm."), USER, journal_handler=journal
        )
    )
    assert result.journal_evidence == []
    assert "Private meal note" in result.answer
    assert "Private meal note" not in str(model.requests)
    assert topics == ["circadian rhythm"]
    assert result.completion_status == "incomplete"


DEVICE_TASK = "For my step counts yesterday, which device should I trust?"


def proposed(intent, *, phrase="yesterday", metrics=("steps",), language="en"):
    return decision(
        intent=intent, metrics=list(metrics), window={"phrase": phrase}, language=language
    )


def route_dialogue(questions, turns):
    model = ScriptedChatModel(turns)
    status, spec, reason = asyncio.run(
        route(
            model,
            [{"role": "user", "content": q} for q in questions],
            resolve("UTC", date(2026, 8, 10)),
            structured=True,
        )
    )
    return status, spec, reason, len(model.requests)


@pytest.mark.parametrize("second", ["summary", "availability", "reference", None])
def test_device_intent_conflict_never_executes_a_verified_but_unrelated_summary(second):
    # A valid date and metric cannot by themselves validate the requested task.
    model = ScriptedChatModel([proposed("summary")] + ([proposed(second)] if second else []))
    tools = FakeToolbox({})
    settings = AssistantSettings(allow_today_override=True, structured_routing=True)
    routed = RoutedAssistant(Assistant(model, tools, settings), MemoryStore())
    result = asyncio.run(routed.ask(request(DEVICE_TASK), USER))
    assert result.status == result.routing_status == "needs_clarification"
    assert result.request_spec["intent"] == "unknown"
    assert result.request_spec["unresolved_fields"] == ["intent"]
    assert "model estimate" in result.answer == result.clarification.fields[0].label
    assert result.conversation_id is not None
    assert not tools.calls and not result.tool_calls and not result.cards
    assert len(model.requests) == 2


@pytest.mark.parametrize(
    "question",
    [
        DEVICE_TASK,
        "Reconcile my steps yesterday.",
        "Estimate my steps across devices for yesterday.",
        "Which watch was closer to the model estimate for my steps yesterday?",
        "My devices disagree on steps yesterday.",
        "Apple Watch reported 5400 steps yesterday, Fitbit 6100. Which is closer?",
        "Compare devices with the model estimate for yesterday's steps.",
    ],
)
def test_independent_task_check_accepts_a_corrected_valid_proposal(question):
    status, spec, _, calls = route_dialogue(
        [question], [proposed("summary"), proposed("device_reconciliation")]
    )
    assert (status, spec.intent, calls) == ("ready", "device_reconciliation", 2)
    assert spec.metrics == ["steps"] and spec.window.start_date == date(2026, 8, 9)


@pytest.mark.parametrize(
    "language, question",
    [
        ("zh", "2026-08-09 \u6b65\u6570\u54ea\u53f0\u8bbe\u5907\u66f4\u51c6\uff1f"),
        ("es", "Mis pasos el 2026-08-09, ¿en qué dispositivo debo confiar?"),
        ("it", "I miei passi del 2026-08-09, di quale dispositivo posso fidarmi?"),
        ("fr", "Mes pas du 2026-08-09, à quel appareil puis-je me fier ?"),
    ],
)
def test_device_request_in_other_supported_languages(language, question):
    wrong = proposed("summary", phrase="2026-08-09", language=language)
    status, spec, _, calls = route_dialogue([question], [wrong, wrong])
    assert status == "needs_clarification" and spec.unresolved_fields == ["intent"]
    assert spec.language == language and calls == 2


def test_correction_must_pass_grounding_and_share_the_existing_retry_budget():
    # Second call now has the right intent but a hallucinated date.
    status, spec, _, calls = route_dialogue(
        [DEVICE_TASK], [proposed("summary"), proposed("device_reconciliation", phrase="today")]
    )
    assert (status, spec.unresolved_fields, calls) == ("needs_clarification", ["time_range"], 2)
    # First call adds an extra metric. The retry fixes it but loses the original intent.
    status, spec, _, calls = route_dialogue(
        [DEVICE_TASK],
        [
            proposed("device_reconciliation", metrics=["steps", "sleep_duration"]),
            proposed("summary"),
        ],
    )
    assert status == "needs_clarification" and calls == 2


def test_device_intent_respects_refusals_before_or_after_a_retry():
    refused = decision("unsupported", reason="other_person")
    for turns in ([refused], [proposed("summary"), refused]):
        status, _, reason, calls = route_dialogue([DEVICE_TASK], turns)
        assert (status, reason, calls) == ("unsupported", "other_person", len(turns))


def test_device_task_survives_slot_replies_but_not_a_new_request():
    history = ["Which device should I trust?", "steps", "yesterday"]
    status, spec, _, calls = route_dialogue(history, [proposed("summary")] * 2)
    assert status == "needs_clarification" and spec.unresolved_fields == ["intent"] and calls == 2
    status, spec, _, calls = route_dialogue(
        history + ["Just show my recorded steps yesterday instead."], [proposed("summary")]
    )
    assert (status, spec.intent, calls) == ("ready", "summary", 1)


@pytest.mark.parametrize(
    "question, intent",
    [
        (DEVICE_TASK, "device_reconciliation"),
        ("Show my watch's recorded steps yesterday.", "summary"),
        ("Don't reconcile my steps yesterday. Just show the totals.", "summary"),
        ("My devices disagree. Just show me the recorded steps yesterday.", "summary"),
        ("What does the HealthOps device reconciliation estimate mean?", "reference"),
        ("How does HealthOps decide which device is closer?", "reference"),
    ],
)
def test_matching_tasks_do_not_spend_an_extra_model_call(question, intent):
    turn = decision(intent=intent) if intent == "reference" else proposed(intent)
    status, spec, _, calls = route_dialogue([question], [turn])
    assert (status, spec.intent, calls) == ("ready", intent, 1)
