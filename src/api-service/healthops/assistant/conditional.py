"""Evidence-dependent analysis with request-scoped tools and server-rendered findings."""

import asyncio
import json
import re

from deepagents import create_deep_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_google_genai import ChatGoogleGenerativeAI

from healthops.assistant import short_path
from healthops.assistant.cards import build_cards
from healthops.assistant.claims import Claim, verify_claim
from healthops.assistant.paired import explain_pairs
from healthops.timing import span


class AnalysisTools(AgentMiddleware):
    """Expose only operations for this analysis, including at execution time."""

    def __init__(self, names):
        self.names = names

    async def awrap_model_call(self, request, handler):
        return await handler(
            request.override(tools=[tool for tool in request.tools if tool.name in self.names])
        )

    async def awrap_tool_call(self, request, handler):
        if request.tool_call["name"] not in self.names:
            raise ValueError("Unsupported analysis operation")
        return await handler(request)


async def analyze(core, request, user_id, state, spec, context):
    question = request.question
    if context:
        try:
            turns = json.loads(context)["user_dialogue"]
            question = " ".join(turn["content"] for turn in turns if turn["role"] == "user")
        except (ValueError, KeyError, TypeError):
            pass
    trace = []
    comparison = ""
    eligible = set()
    lock = asyncio.Lock()
    paired = False
    citations = set()
    project_excerpt = ""
    requested_project = bool(
        re.search(r"connector|import coverage|HealthOps (?:calculate|compute)", question, re.I)
    )

    async def lookup_reference() -> str:
        """Retrieve project documentation for the confirmed metric and connector question."""
        nonlocal project_excerpt
        async with lock:
            if (
                "lookup_reference" not in trace
                and len(state.records) < core.settings.max_tool_calls
            ):
                trace.append("lookup_reference")
                result = await core.toolbox.execute(
                    "lookup_reference",
                    json.dumps(
                        {"query": f"{spec.condition_metric} connector coverage and calculation"}
                    ),
                    user_id,
                    state.semantics.timezone,
                    request.provider,
                )
                state.records.append(result.record)
                if result.record.status == "ok":
                    evidence = dict(
                        tool="lookup_reference",
                        arguments=result.record.arguments,
                        result=result.result,
                    )
                    size = len(json.dumps([*state.evidence, evidence], default=str).encode())
                    if size <= core.settings.evidence_budget_bytes:
                        state.evidence.append(evidence)
                        cards = build_cards(state.evidence)
                        for card in cards:
                            if card.kind == "reference":
                                claim = verify_claim(
                                    Claim(type="reference", evidence_id=card.evidence_id), cards
                                )
                                if claim.valid:
                                    state.claims.append(claim)
                                    citations.add(card.evidence_id)
                                    project_excerpt = project_excerpt or claim.sentence
            return project_excerpt or "No supported project excerpt."

    async def public_reference() -> str:
        """Look up the confirmed public topic independently of the personal comparison."""
        from healthops.assistant.public_knowledge import lookup

        async with lock:
            if getattr(state, "public_reference", None) is None:
                trace.append("public_reference")
                state.public_reference = await lookup(spec.public_topic, spec.public_kind)
            return json.dumps(state.public_reference)

    async def period_comparison() -> str:
        """Compare the trigger metric and return verified directions by source."""
        nonlocal comparison
        async with lock:
            if not comparison:
                trace.append("period_comparison")
                premise = spec.model_copy(update={"metrics": [spec.condition_metric]})
                await short_path.execute(core, request, user_id, state, premise)
                comparison = state.answer
            cards = [c for c in build_cards(state.evidence) if c.kind == "comparison"]
            citations.update(c.evidence_id for c in cards)
            eligible.update(
                c.provider
                for c in cards
                if c.direction == spec.condition_direction
                and state.explanation_status == "verified"
            )
            return json.dumps(
                [
                    dict(source=c.provider, direction=c.direction, evidence_id=c.evidence_id)
                    for c in cards
                ]
            )

    async def paired_records() -> str:
        """Analyze the two confirmed metrics only for sources that meet the requested condition."""
        nonlocal paired
        async with lock:
            if not eligible or state.status:
                return "No confirmed qualifying source. Check the comparison first."
            if not paired:
                trace.append("paired_records")
                summary = spec.model_copy(update={"intent": "summary", "baseline": None})
                await short_path.execute(core, request, user_id, state, summary)
                if not state.status:
                    explain_pairs(state, short_path.next_day(context or request.question), eligible)
                    paired = True
                    for series in state.paired_analysis["series"]:
                        citations.update(series["evidence_ids"])
                state.answer = comparison + " " + state.answer
            return json.dumps(
                [
                    dict(evidence_ids=s["evidence_ids"], n=len(s["points"]), r=s["r"])
                    for s in getattr(state, "paired_analysis", {}).get("series", [])
                ]
            )

    final_ids = None
    status = "completed"
    try:
        model = ChatGoogleGenerativeAI(
            model=core.model.info.name.removeprefix("google/"),
            vertexai=True,
            project=core.settings.vertex_project,
            location=core.settings.vertex_location,
            max_tokens=384,
            max_retries=0,
        )
        tools = [period_comparison, paired_records]
        if requested_project:
            tools.append(lookup_reference)
        if spec.public_topic:
            tools.append(public_reference)
        trigger = f"{spec.condition_metric}: {spec.condition_direction}"
        agent = create_deep_agent(
            model=model,
            tools=tools,
            middleware=[AnalysisTools({tool.__name__ for tool in tools})],
            system_prompt=(
                "Call period_comparison first. Read its result. If any source meets the trigger, "
                "call paired_records; otherwise skip it. When public_reference is available, "
                "use it for the independent public question regardless of the comparison. "
                "Use lookup_reference when available for project documentation. Finish with just "
                "a JSON array containing every supporting personal and project evidence ID."
            ),
        )
        with span("conditional_agent"):
            async with asyncio.timeout(12):
                result = await agent.ainvoke(
                    {
                        "messages": [
                            {
                                "role": "user",
                                "content": f"Trigger: {trigger}. Request: {question}",
                            }
                        ]
                    },
                    config={"recursion_limit": 12},
                )
                try:
                    final_ids = json.loads(result["messages"][-1].text.strip())
                except ValueError:
                    pass
    except Exception:
        status = "unavailable"

    # Only completed tools can contribute findings. Keep partial evidence on early termination.
    if not comparison and not state.status:
        await period_comparison()
        status = "fallback"
    if not state.status and not paired:
        if eligible:
            state.answer = comparison + " The follow-up association was not completed."
            status = "partial"
        else:
            state.answer = (
                comparison
                + " No source established the requested change; the follow-up was skipped."
            )
    if (
        not state.status
        and comparison
        and all(
            c.direction == "unavailable"
            for c in build_cards(state.evidence)
            if c.kind == "comparison"
        )
    ):
        state.finish("insufficient_data", state.answer)
    if requested_project:
        state.answer += " " + (
            project_excerpt or "No supporting project documentation was retrieved."
        )
    ids_match = (
        isinstance(final_ids, list)
        and all(isinstance(i, str) for i in final_ids)
        and set(final_ids) == citations
    )
    analysis = getattr(state, "paired_analysis", {"series": []})
    analysis.update(
        agent_status=status,
        operations=trace,
        condition_direction=spec.condition_direction,
        evidence_ids=sorted(citations),
        citation_status="matched" if ids_match else "server_fallback",
    )
    state.paired_analysis = analysis
