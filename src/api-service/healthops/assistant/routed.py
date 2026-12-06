"""LangGraph intake followed by the existing bounded evidence/tool graph.

Only clarification state is durable. No DB connection or model request remains open while
waiting for a human; a later HTTP request routes the saved transcript again.
"""

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from healthops.assistant.contracts import AskResponse
from healthops.assistant.conversations import ConversationConflict
from healthops.assistant.model import MODEL_UNAVAILABLE, ModelConnectionError, ModelError
from healthops.assistant.orchestrator import REFUSAL_TEXT, TodayOverrideNotAllowed, _RunState
from healthops.assistant.routing import (
    DateWindow,
    RequestSpec,
    clarification,
    clarification_form,
    grounded_metric,
    route,
)
from healthops.assistant.security import intake_issue, record_block, refusal
from healthops.assistant.time_semantics import resolve
from healthops.schemas import Metric
from healthops.timing import measured, span


class IntakeState(TypedDict, total=False):
    """Request-local graph state. Each node returns the keys it produced."""

    decision: str
    spec: dict
    response: AskResponse


class RoutedAssistant:
    def __init__(self, assistant, store):
        self.assistant = assistant
        self.store = store

    async def ask(self, request, user_id, *, journal_handler=None, records_owner=None):
        core = self.assistant
        if request.today is not None and not core.settings.allow_today_override:
            raise TodayOverrideNotAllowed()
        semantics = resolve(request.timezone, request.today)
        messages = []
        rounds = 0
        expires_at = datetime.now(UTC) + timedelta(hours=1)
        if request.conversation_id:
            with span("conversation_load"):
                saved = await asyncio.to_thread(
                    self.store.load, request.conversation_id, user_id, request.conversation_version
                )
            if (
                saved["timezone"] != request.timezone
                or saved["provider"] != request.provider
                or (request.today is not None and str(request.today) != saved["today"])
            ):
                raise ConversationConflict()
            from datetime import date

            semantics = resolve(saved["timezone"], date.fromisoformat(saved["today"]))
            messages = saved["messages"]
            rounds = saved["rounds"]
            expires_at = (
                datetime.fromisoformat(saved["expires_at"]) if saved.get("expires_at") else None
            )
        messages.append({"role": "user", "content": request.question})

        def reply(status, answer, decision=None, spec=None):
            state = _RunState(semantics)
            state.finish(status, answer)
            state.explanation_status = "not_applicable"
            response = core._response(state)
            response.routing_status = decision
            response.request_spec = spec
            return response

        @measured("conversation_save")
        async def save(pending, spec=None):
            payload = {
                "messages": messages,
                "timezone": semantics.timezone,
                "provider": request.provider,
                "today": str(semantics.today),
                "rounds": rounds + 1,
                "expires_at": expires_at.isoformat() if expires_at else None,
                "request_spec": spec,
            }
            return await asyncio.to_thread(
                self.store.save,
                request.conversation_id,
                user_id,
                request.conversation_version,
                payload,
                pending,
            )

        if request.cancel:
            await save(False)
            return reply("refused", "Clarification cancelled. Start a new question.", "cancelled")

        # Recheck saved user turns too. A rejected continuation is never persisted
        # and does not consume the pending conversation version.
        for message in messages:
            if message["role"] == "user" and (issue := intake_issue(message["content"])):
                record_block("intake", issue)
                return reply("refused", refusal(request.question, issue), "unsupported")

        journal_part = None
        if journal_handler:
            journal = await journal_handler(semantics)
            from healthops.assistant.workout_metrics import WorkoutMetricReport

            if isinstance(journal, WorkoutMetricReport):
                if request.conversation_id:
                    await save(False)
                response = reply(
                    "answered" if journal.has_readings else "insufficient_data",
                    journal.answer,
                    "ready",
                )
                if journal.evidence["metric"] == "sleep_duration":
                    response.workout_sleep = journal.evidence
                response.workout_metric = journal.evidence
                response.journal_evidence = journal.rows
                return response
            from healthops.assistant.journal_intake import JournalWithFollowup

            if isinstance(journal, JournalWithFollowup):
                journal_part = journal
                request = request.model_copy(update={"question": journal.question})
                messages[-1]["content"] = journal.question
            elif journal:
                rows, answer, receipt = journal
                response = reply("answered", answer)
                response.journal_evidence = rows
                response.journal_receipt = receipt
                return response

        async def intake(_):
            response = None
            with span("router_queue"):
                await core._gate.acquire()
            try:
                decision, spec, reason = await route(
                    core.model, messages, semantics, structured=core.settings.structured_routing
                )
            finally:
                core._gate.release()
            if (
                journal_part
                and journal_part.inherited_day
                and decision != "unsupported"
                and spec.intent == "summary"
            ):
                day = journal_part.inherited_day
                spec.window = DateWindow(start_date=day, end_date=day)
                if not spec.metrics:
                    candidates = [m for m in Metric if grounded_metric(m, [journal_part.question])]
                    if len(candidates) == 1:
                        spec.metrics = candidates
                resolved = {"time_range"}
                if spec.metrics:
                    resolved.add("metrics")
                spec.unresolved_fields = [f for f in spec.unresolved_fields if f not in resolved]
                if not spec.unresolved_fields:
                    decision = "ready"
                # A personal measurement clause does not request a public definition.
                if spec.public_topic and any(
                    spec.public_topic.casefold() == m.value.replace("_", " ") for m in spec.metrics
                ):
                    spec.public_topic = ""
            if (
                journal_part
                and decision == "ready"
                and spec.intent == "reference"
                and journal_part.definition_topic
                and not spec.public_topic
            ):
                from healthops.assistant.public_knowledge import safe_topic

                if safe_topic(journal_part.definition_topic):
                    spec.public_topic = journal_part.definition_topic
            spec_json = spec.model_dump(mode="json")
            if not spec.public_topic:
                spec_json.pop("public_kind", None)
                spec_json.pop("public_topic", None)
            if decision == "needs_clarification":
                if rounds >= 3:
                    await save(False)
                    response = reply(
                        "needs_clarification",
                        "Clarification limit reached. Start a new question "
                        "with explicit dates and metrics.",
                        decision,
                        spec_json,
                    )
                else:
                    answer = clarification(spec)
                    messages.append({"role": "assistant", "content": answer})
                    cid, version = await save(True, spec_json)
                    response = reply("needs_clarification", answer, decision, spec_json)
                    response.conversation_id = cid
                    response.conversation_version = version
                    response.clarification = clarification_form(spec)
                    response.conversation_expires_at = expires_at
            elif decision == "unsupported":
                await save(False)
                answer = REFUSAL_TEXT[reason]
                if (
                    reason == "out_of_scope"
                    and spec.intent == "device_reconciliation"
                    and spec.window
                    and spec.window.start_date != spec.window.end_date
                ):
                    answer = (
                        "Reconciliation estimates one day at a time using its history window. "
                        "Please ask for one date and one supported metric: sleep duration, "
                        "steps, or resting heart rate."
                    )
                response = reply("refused", answer, decision, spec_json)
            else:
                # Compare-and-swap BEFORE executing tools: only one reply can consume a version.
                await save(False)
            update = {"decision": decision, "spec": spec_json}
            return update if response is None else update | {"response": response}

        async def execute(state):
            effective = request.model_copy(update={"today": None})
            if journal_part and not effective.provider:
                # A literal acquisition channel unambiguously narrows the current user's records.
                aliases = {
                    "google health": "google_health",
                    "apple health": "healthkit",
                    "healthkit": "healthkit",
                }
                channels = {
                    v
                    for k, v in aliases.items()
                    if re.search(r"\b" + k + r"\b", request.question, re.I)
                }
                if len(channels) == 1:
                    effective = effective.model_copy(update={"provider": channels.pop()})
            context = json.dumps(
                {"user_dialogue": messages, "confirmed_request": state["spec"]},
                ensure_ascii=False,
            )
            spec = RequestSpec.model_validate(state["spec"])
            if spec.intent == "reference" and spec.public_topic:
                response = reply("answered", "", "ready", state["spec"])
            else:
                response = await core.ask(
                    effective,
                    records_owner or user_id,
                    today=semantics.today,
                    context=context,
                    request_spec=spec,
                )
            response.routing_status = "ready"
            response.request_spec = state["spec"]
            return {"response": response}

        graph = StateGraph(IntakeState)
        graph.add_node("router", intake)
        graph.add_node("execute", execute)
        graph.add_edge(START, "router")
        graph.add_conditional_edges(
            "router",
            lambda s: "execute" if s["decision"] == "ready" else "end",
            {"execute": "execute", "end": END},
        )
        graph.add_edge("execute", END)
        try:
            deadline = asyncio.get_running_loop().time() + core.settings.deadline_seconds
            async with asyncio.timeout_at(deadline):
                if len(json.dumps(messages)) > min(
                    16000, core.settings.model_context_budget_chars // 2
                ):
                    return reply(
                        "budget_exceeded",
                        "Clarification context is too long. Start a shorter question.",
                    )
                with tracing_context(enabled=False):
                    final = await graph.compile().ainvoke({})
        except ModelConnectionError:
            return reply("model_error", MODEL_UNAVAILABLE)
        except ModelError:
            return reply("model_error", "The router could not interpret the request. Please retry.")
        except TimeoutError:
            return reply(
                "budget_exceeded",
                "The request exceeded its time budget. Please start a new question.",
            )
        response = final["response"]
        spec = response.request_spec or {}
        if spec.get("public_topic") and response.status in {
            "answered",
            "insufficient_data",
            "needs_clarification",
        }:
            from healthops.assistant.public_knowledge import lookup, search_wikipedia

            with span("public_knowledge"):
                try:
                    async with asyncio.timeout_at(deadline):
                        source = response.public_reference or (
                            await search_wikipedia(spec["public_topic"])
                            if spec["public_kind"] == "definition"
                            else await lookup(spec["public_topic"], "guidance")
                        )
                except TimeoutError:
                    source = {"kind": spec["public_kind"], "status": "unavailable"}
            response.public_reference = source
            if source["status"] == "used":
                text = f"{source['title']}: {source['excerpt']} ({source['url']})"
            elif source["status"] == "unavailable":
                text = "The public source could not be reached."
            else:
                text = "No supporting public passage was found for this question."
            response.answer = (response.answer + "\n\n" + text).strip()
            if source["status"] != "used" and spec["intent"] != "reference":
                response.completion_status = "incomplete"
            if response.status == "answered" and spec["intent"] == "reference":
                response.completion_status = (
                    "complete" if source["status"] == "used" else "incomplete"
                )
                if source["status"] != "used":
                    response.status = "insufficient_data"
        if journal_part:
            response.answer = journal_part.answer + "\n\n" + response.answer
            response.journal_evidence = journal_part.rows
        return response
