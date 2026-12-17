"""Scoped device plan, actual graph and verifier, scripted models and synthetic readings."""

import asyncio
from datetime import timedelta

import pytest
from test_assistant import NY, USER, FakeToolbox, call
from test_assistant_narrative import draft
from test_assistant_routing import MemoryStore, decision
from test_reconcile import DAY, Predictor, result, spec

from healthops.assistant.contracts import AskRequest
from healthops.assistant.model import ModelTurn, ScriptedChatModel
from healthops.assistant.orchestrator import Assistant, AssistantSettings
from healthops.assistant.routed import RoutedAssistant
from healthops.timing import request_timing

QUESTION = "For my step counts yesterday, which device should I trust?"
TODAY = DAY + timedelta(days=1)


def ask(readings, *, writer=None, question=QUESTION, **limits):
    proposal = decision(
        intent="device_reconciliation", metrics=["steps"], window={"phrase": "yesterday"}
    )
    model = ScriptedChatModel([proposal])
    tools = FakeToolbox({"reconcile_devices": readings.model_dump(mode="json")})
    settings = AssistantSettings(
        structured_routing=True,
        deterministic_reconciliation=True,
        allow_today_override=True,
        narrative_enabled=writer is not None,
        **limits,
    )
    routed = RoutedAssistant(Assistant(model, tools, settings, writer_model=writer), MemoryStore())
    with request_timing() as timing:
        response = asyncio.run(
            routed.ask(AskRequest(question=question, timezone=NY, today=TODAY), USER)
        )
    stages = [s.stage for s in timing.spans]
    assert len(model.requests) == stages.count("router") == 1
    assert "tool_model" not in stages and "repair_model" not in stages
    return response, tools, stages


@pytest.mark.parametrize(
    "data, claim, status",
    [
        (result(), "device_attribution", "answered"),
        (result(gh_days=[]), "value_on_date", "answered"),
        (result(predictor=Predictor((7500, 8000, 8500))), "value_on_date", "answered"),
        (result(hk_days=[], gh_days=[], first_day=None), "missing_data", "insufficient_data"),
    ],
)
def test_server_plan_uses_existing_scope_verification_and_coverage(data, claim, status):
    response, tools, stages = ask(data)
    assert tools.calls[0] == (
        "reconcile_devices",
        {"date": str(DAY), "metric": "steps", "timezone": NY},
        USER,
    )
    assert [name for name, _, _ in tools.calls] == ["reconcile_devices", "state_findings"]
    assert all(not record.model_arguments for record in response.tool_calls)
    assert stages.count("tool_execution") == 2 and stages.count("verification") == 1
    assert response.status == status and response.completion_status == "complete"
    assert response.coverage[0].reported and response.explanation_status == "verified"
    assert response.claims[0].valid and response.claims[0].claim.type == claim
    assert response.claims[0].sentence == response.answer
    assert all(text in response.answer for text in response.cards[0].warning_text)
    if claim == "device_attribution":
        assert "Google Health is farther" in response.answer
        assert "does not establish which device is more accurate" in response.answer
    else:
        assert "is farther" not in response.answer


@pytest.mark.parametrize("repair", [True, False])
def test_reconciliation_preserves_writer_editor_and_final_fallback(repair):
    writer = ScriptedChatModel(
        [
            draft("You recorded 999999 steps.", ["e1"]),
            draft("Apple Health is closer to the estimate than Google Health.", ["e1"])
            if repair
            else ModelTurn(text="invalid"),
        ]
    )
    response, _, stages = ask(
        result(), writer=writer, question="Reconcile my steps between devices for yesterday"
    )
    assert stages.count("writer") == stages.count("editor") == 1
    assert all(not tools for _, tools in writer.requests)
    assert response.narrative_check_reason == "unsupported_number"
    assert response.narrative_edit_attempted and "999999" not in response.answer
    assert response.completion_status == "complete"
    if repair:
        assert response.narrative_status == "generated"
        assert response.explanation_status == "model_generated"
    else:
        assert response.narrative_status == "fallback"
        assert response.narrative_reason == "invalid_response_shape"
        assert response.explanation_status == "verified"
        assert "not clinically validated" in response.answer
        assert response.answer == response.claims[0].sentence


def test_budget_and_disagreeing_evidence_prevent_narration():
    writer = ScriptedChatModel([])
    limited, tools, _ = ask(result(), writer=writer, max_tool_calls=1)
    assert limited.status == "budget_exceeded" and len(tools.calls) == 1
    assert not limited.claims
    mismatch, _, _ = ask(result(metric="sleep_duration"), writer=writer)
    assert mismatch.status == "tool_error" and not mismatch.cards
    assert not writer.requests


@pytest.mark.parametrize(
    "options",
    [
        {"provider": "healthkit"},
        {"question": "Show me the steps recorded yesterday."},
        {"question": "Reconcile what my Apple Watch recorded yesterday."},
        {"spec_changes": {"public_topic": "exercise"}},
        {"spec_changes": {"unresolved_fields": ["time_range"]}},
        {"spec_changes": {"metrics": ["steps", "sleep_duration"]}},
        {"enable": False},
        {"structured": False},
    ],
)
def test_ineligible_requests_still_use_model_loop(options):
    decline = ModelTurn(tool_calls=[call("decline_request", category="out_of_scope")])
    model = ScriptedChatModel([decline])
    tools = FakeToolbox({})
    assistant = Assistant(
        model,
        tools,
        AssistantSettings(
            structured_routing=options.get("structured", True),
            deterministic_reconciliation=options.get("enable", True),
        ),
    )
    request = AskRequest(
        question=options.get("question", QUESTION), timezone=NY, provider=options.get("provider")
    )
    resolved = spec().model_copy(update=options.get("spec_changes", {}))
    response = asyncio.run(assistant.ask(request, USER, TODAY, request_spec=resolved))
    assert response.status == "refused" and len(model.requests) == 1
    assert [name for name, _, _ in tools.calls] == ["decline_request"]
