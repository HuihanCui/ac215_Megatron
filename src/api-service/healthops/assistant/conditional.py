"""Conditional multi-step analysis: a Deep Agents planner over request-scoped tools.

The router has already fixed the scope: the user, both windows, the trigger metric and
direction, and the follow-up metrics the user named. Within that scope the agent decides what
to run next from what earlier tools returned. It checks the trigger, computes an association
for each follow-up metric only where a source met the trigger, and adds project or public
references when the question asks for them, in the same turn if it wants.

Python owns everything that touches data. Each tool validates its argument against the
confirmed request, enforces the dependency between steps (an association needs a qualifying
comparison first) and the tool budget, and records evidence. The answer is rendered from
verified cards, never from model prose. The agent's final message is the list of evidence IDs
it relied on, which is compared with the IDs the tools produced.

Deep Agents' built-in file, shell and subagent tools are withheld by middleware: a health-data
request needs none of them, and the allowlist is enforced again when a tool is executed.
"""

import asyncio
import json
import re

from deepagents import create_deep_agent
from langchain.agents.middleware import AgentMiddleware

from healthops.assistant import short_path
from healthops.assistant.cards import build_cards
from healthops.assistant.claims import Claim, verify_claim
from healthops.assistant.model import ModelError
from healthops.assistant.paired import explain_pairs
from healthops.schemas import Metric
from healthops.timing import span

AGENT_TIMEOUT_SECONDS = 15

SYSTEM_PROMPT = """You run one personal analysis whose scope is already confirmed.
Trigger: {trigger}. Follow-up metrics: {followups}.
period_comparison reports, for each data source, whether the trigger metric moved in the
trigger direction between the confirmed windows. An association is only meaningful for a
source where it did, so paired_records refuses until a source qualifies. When one does, call
paired_records once for each follow-up metric. When none does, do not call it.
{references}Decide the order yourself; independent calls may share one turn.
Finish with only a JSON array of every evidence ID the tool results returned."""


class AnalysisTools(AgentMiddleware):
    """Expose only operations for this analysis, including at execution time."""

    def __init__(self, names):
        self.names = names

    async def awrap_model_call(self, request, handler):
        scoped = request.override(tools=[tool for tool in request.tools if tool.name in self.names])
        # Each model turn is nested inside conditional_agent, which owns token accounting.
        with span("conditional_model"):
            return await handler(scoped)

    async def awrap_tool_call(self, request, handler):
        if request.tool_call["name"] not in self.names:
            raise ValueError("Unsupported analysis operation")
        return await handler(request)


async def agent_model(model, *, max_tokens):
    """The LangChain model for the analysis agent, built by the configured adapter."""
    build = getattr(model, "langchain_model", None)
    if build is None:
        raise ModelError("This model adapter cannot run the analysis agent.")
    return await build(max_tokens=max_tokens)


async def analyze(core, request, user_id, state, spec, context):
    question = request.question
    if context:
        try:
            turns = json.loads(context)["user_dialogue"]
            question = " ".join(turn["content"] for turn in turns if turn["role"] == "user")
        except (ValueError, KeyError, TypeError):
            pass
    trigger = Metric(spec.condition_metric)
    followups = [Metric(m).value for m in spec.metrics if Metric(m) != trigger]
    alignment = short_path.next_day(context or request.question)
    lock = asyncio.Lock()
    steps = []  # (operation, metric) in the order the agent ran them
    citations = set()
    eligible = set()  # providers whose trigger comparison met the requested direction
    fetched = set()  # metrics whose daily summaries are already evidence
    paired = []  # follow-up metrics associated so far
    compared = False
    comparison = ""
    pair_text = ""
    project_excerpt = ""
    requested_project = bool(
        re.search(r"connector|import coverage|HealthOps (?:calculate|compute)", question, re.I)
    )

    async def lookup_reference() -> str:
        """Retrieve project documentation for the confirmed metric and connector question."""
        nonlocal project_excerpt
        async with lock:
            if (
                "lookup_reference" not in [name for name, _ in steps]
                and len(state.records) < core.settings.max_tool_calls
            ):
                steps.append(("lookup_reference", None))
                result = await core.toolbox.execute(
                    "lookup_reference",
                    json.dumps({"query": f"{trigger.value} connector coverage and calculation"}),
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
                steps.append(("public_reference", None))
                state.public_reference = await lookup(spec.public_topic, spec.public_kind)
            return json.dumps(state.public_reference)

    async def period_comparison() -> str:
        """Compare the trigger metric between the confirmed windows, per data source."""
        nonlocal compared, comparison
        async with lock:
            if not compared:
                compared = True
                steps.append(("period_comparison", trigger.value))
                premise = spec.model_copy(update={"metrics": [trigger]})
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
                    dict(
                        source=c.provider,
                        direction=c.direction,
                        met_trigger=c.provider in eligible,
                        evidence_id=c.evidence_id,
                    )
                    for c in cards
                ]
            )

    async def paired_records(metric: str = "") -> str:
        """Associate the trigger metric with one follow-up metric over the current window.

        Only sources whose trigger comparison met the requested direction are analysed, so
        call period_comparison first. metric must be one of the confirmed follow-up metrics;
        it may be omitted when there is only one.
        """
        nonlocal pair_text
        async with lock:
            if not compared:
                return "Call period_comparison first."
            if state.status or not eligible:
                return "No source met the trigger, so no association is computed."
            choice = metric or (followups[0] if len(followups) == 1 else "")
            if choice not in followups:
                return "Choose metric from: " + ", ".join(followups)
            if choice not in paired:
                if len(state.records) >= core.settings.max_tool_calls:
                    return "The tool budget is spent."
                steps.append(("paired_records", choice))
                missing = [Metric(m) for m in (trigger.value, choice) if m not in fetched]
                if missing:
                    summary = spec.model_copy(
                        update={"intent": "summary", "baseline": None, "metrics": missing}
                    )
                    await short_path.execute(core, request, user_id, state, summary)
                    if state.status:
                        return "The daily values could not be read."
                    fetched.update(m.value for m in missing)
                paired.append(choice)
                explain_pairs(
                    state,
                    alignment,
                    eligible,
                    metric_pairs={frozenset((trigger.value, m)) for m in paired},
                )
                pair_text = state.answer
                for series in state.paired_analysis["series"]:
                    citations.update(series["evidence_ids"])
            return json.dumps(
                [
                    dict(
                        source=s["provider"],
                        evidence_ids=s["evidence_ids"],
                        n=len(s["points"]),
                        r=s["r"],
                    )
                    for s in state.paired_analysis["series"]
                    if choice in (s["x_metric"], s["y_metric"])
                ]
            )

    tools = [period_comparison, paired_records]
    references = ""
    if requested_project:
        tools.append(lookup_reference)
        references += "lookup_reference returns the project documentation the request asks for. "
    if spec.public_topic:
        tools.append(public_reference)
        references += "public_reference answers the request's general public question. "
    final_ids = None
    status = "completed"
    try:
        model = await agent_model(core.model, max_tokens=384)
        agent = create_deep_agent(
            model=model,
            tools=tools,
            middleware=[AnalysisTools({tool.__name__ for tool in tools})],
            system_prompt=SYSTEM_PROMPT.format(
                trigger=f"{trigger.value} {spec.condition_direction}",
                followups=", ".join(followups),
                references=references,
            ),
        )
        with span("conditional_agent") as timing:
            timing.model = core.model.info.name
            async with asyncio.timeout(AGENT_TIMEOUT_SECONDS):
                result = await agent.ainvoke(
                    {"messages": [{"role": "user", "content": question}]},
                    # Two graph steps per model turn: a comparison, one turn per follow-up,
                    # optional references and the final answer, with room for one retry.
                    config={"recursion_limit": 2 * (len(tools) + len(followups)) + 6},
                )
                usage = [m.usage_metadata for m in result["messages"] if m.type == "ai"]
                usage = [u for u in usage if u]
                timing.prompt_tokens = sum(u["input_tokens"] for u in usage)
                timing.completion_tokens = sum(u["output_tokens"] for u in usage)
                try:
                    final_ids = json.loads(result["messages"][-1].text.strip())
                except ValueError:
                    pass
    except Exception:
        status = "unavailable"

    # Only completed tools contribute findings. Keep partial evidence on early termination.
    if not compared and not state.status:
        await period_comparison()
        status = "fallback"
    if not state.status:
        skipped = [m for m in followups if m not in paired]
        note = ""
        if not eligible:
            note = "No source established the requested change; the follow-up was skipped."
        elif not paired:
            note = "The follow-up association was not completed."
            status = "partial"
        elif skipped:
            names = " and ".join(m.replace("_", " ") for m in skipped)
            note = f"The association with {names} was not completed."
            status = "partial"
        state.answer = " ".join(part for part in (comparison, pair_text, note) if part)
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
        operations=[name for name, _ in steps],
        steps=[dict(operation=name, metric=metric) for name, metric in steps],
        follow_up_metrics=followups,
        condition_direction=spec.condition_direction,
        evidence_ids=sorted(citations),
        citation_status="matched" if ids_match else "server_fallback",
    )
    state.paired_analysis = analysis
