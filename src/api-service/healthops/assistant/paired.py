"""Descriptive same-calendar-day HRV and sleep comparisons, scoped to returned cards."""

import asyncio
import logging
from statistics import StatisticsError, correlation

import httpx
from deepagents import create_deep_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_google_genai import ChatGoogleGenerativeAI

from healthops.assistant.cards import build_cards
from healthops.timing import span


def pair_cards(cards):
    output = []
    for hrv in cards:
        if hrv.kind != "daily_table" or hrv.metric not in {"hrv_rmssd", "hrv_sdnn"}:
            continue
        for sleep in cards:
            if sleep.metric != "sleep_duration" or sleep.provider != hrv.provider:
                continue
            if sleep.unit != "s" or hrv.unit != "ms":
                continue
            dates = {r.date: r for r in sleep.rows if r.quality == "value"}
            rows = [
                (r, dates[r.date]) for r in hrv.rows if r.quality == "value" and r.date in dates
            ]
            points = [
                dict(date=h.date, hours=float(s.value) / 3600, ms=float(h.value)) for h, s in rows
            ]
            coefficient = None
            if len(points) >= 3 and len({(h.kind, s.kind) for h, s in rows}) == 1:
                try:
                    coefficient = round(
                        correlation([p["hours"] for p in points], [p["ms"] for p in points]), 2
                    )
                except StatisticsError:
                    pass
            output.append(
                dict(
                    provider=hrv.provider,
                    metric=hrv.metric,
                    points=points,
                    evidence_ids=[hrv.evidence_id, sleep.evidence_id],
                    r=coefficient,
                )
            )
    return output


class DomainToolsOnly(AgentMiddleware):
    def __init__(self, tool_budget):
        self.tool_budget = tool_budget
        self.model_budget = 3

    async def awrap_model_call(self, request, handler):
        if self.model_budget <= 0:
            raise ValueError("Model budget reached")
        self.model_budget -= 1
        tools = [
            t
            for t in request.tools
            if getattr(t, "name", "") in {"paired_records", "hrv_reference", "research_reference"}
        ]
        return await handler(request.override(tools=tools))

    async def awrap_tool_call(self, request, handler):
        if request.tool_call["name"] not in {
            "paired_records",
            "hrv_reference",
            "research_reference",
        }:
            raise ValueError("Unsupported analysis tool")
        if self.tool_budget <= 0:
            raise ValueError("Tool budget reached")
        self.tool_budget -= 1
        return await handler(request)


async def load_wikipedia(analysis):
    analysis["wikipedia_status"] = "no_extract"
    try:
        url = "https://en.wikipedia.org/w/api.php"
        async with httpx.AsyncClient(timeout=4) as client:
            response = await client.get(
                url,
                params=dict(
                    action="query",
                    format="json",
                    titles="Heart rate variability",
                    prop="info|extracts",
                    exintro=1,
                    explaintext=1,
                    exsentences=1,
                    inprop="url",
                ),
                headers={
                    "User-Agent": (
                        "HealthOps/1.0 (https://github.com/HuihanCui/ac215_Megatron; "
                        "educational medical terminology lookup)"
                    )
                },
            )
            response.raise_for_status()
            page = next(iter(response.json()["query"]["pages"].values()))
            if page.get("title") == "Heart rate variability" and page.get("extract", "").strip():
                analysis["wikipedia_status"] = "retrieved"
                analysis["definition"] = page.get("extract", "")[:500]
                analysis["reference"] = "https://en.wikipedia.org/wiki/Heart_rate_variability"
    except (httpx.HTTPError, ValueError, KeyError, StopIteration, TypeError):
        analysis["wikipedia_status"] = "unavailable"


async def explain_pairs(core, state):
    pairs = pair_cards(build_cards(state.evidence))
    state.paired_analysis = {"series": pairs, "reference": None, "agent_status": "not_run"}
    summaries = []
    for series in pairs:
        count = len(series["points"])
        r = series["r"]
        provider = series["provider"].replace("_", " ").title()
        label = f"{provider} {series['metric'].upper().replace('_', ' ')}"
        if not count:
            detail = "there were no dates with both measurements"
        elif r is None:
            points = series["points"]
            hours = [point["hours"] for point in points]
            ms = [point["ms"] for point in points]
            detail = (
                f"sleep ranged from {min(hours):.1f} to {max(hours):.1f} hours and "
                f"HRV from {min(ms):g} to {max(ms):g} ms. "
                "These observations do not support a correlation estimate"
            )
        else:
            if abs(r) < 0.2:
                pattern = "there was little apparent linear relationship"
            elif r > 0:
                pattern = "longer sleep tended to coincide with higher HRV"
            else:
                pattern = "longer sleep tended to coincide with lower HRV"
            detail = f"{pattern} (Pearson r = {r:.2f})"
            if count < 7:
                detail += (
                    ". With so few observations, one day can change this pattern substantially"
                )
        summaries.append(f"Across {count} paired days in your {label} records, {detail}.")
    state.answer = " ".join(summaries) or "No comparable same-source sleep and HRV records."
    state.answer += " These observations cannot establish cause."
    if state.request_spec.baseline:
        baseline = [
            c
            for c in build_cards(state.evidence)
            if c.kind == "comparison" and c.metric in {"hrv_sdnn", "hrv_rmssd"}
        ]
        for card in baseline:
            state.answer += f" {card.provider} {card.metric} versus baseline: {card.direction}."

    with span("wikipedia_lookup"):
        await load_wikipedia(state.paired_analysis)
    if not pairs:
        return

    def paired_records() -> str:
        """Inspect pair counts and descriptive association for the confirmed window."""
        return state.answer

    def hrv_reference() -> str:
        """Read the public HRV background lookup result for this request."""
        return state.paired_analysis.get("definition") or state.paired_analysis["wikipedia_status"]

    async def research_reference() -> str:
        """Find a review about sleep duration and HRV for optional further reading."""
        async with httpx.AsyncClient(timeout=4) as client:
            response = await client.get(
                "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                params={
                    "db": "pubmed",
                    "retmode": "json",
                    "retmax": 1,
                    "term": '"heart rate variability"[Title/Abstract] AND '
                    '("sleep duration"[Title/Abstract] OR '
                    '"sleep deprivation"[Title/Abstract]) AND review[pt]',
                },
            )
            response.raise_for_status()
            ids = response.json()["esearchresult"]["idlist"]
            if ids and ids[0].isascii() and ids[0].isdigit():
                state.paired_analysis["further_reading"] = (
                    f"https://pubmed.ncbi.nlm.nih.gov/{ids[0]}/"
                )
                return "Review indexed; provided as further reading only."
        return "No matching review found."

    try:
        model = ChatGoogleGenerativeAI(
            model=core.model.info.name.removeprefix("google/"),
            vertexai=True,
            project=core.settings.vertex_project,
            location=core.settings.vertex_location,
            max_tokens=256,
            max_retries=0,
        )
        agent = create_deep_agent(
            model=model,
            tools=[paired_records, hrv_reference, research_reference],
            middleware=[
                DomainToolsOnly(max(0, min(core.settings.max_tool_calls, 6) - len(state.records)))
            ],
            system_prompt=(
                "Write the answer by copying the supplied verified findings verbatim. "
                "Optionally introduce them with: Here is what your paired records show. "
                "Select a definition or review if useful."
            ),
        )
        with span("paired_agent"):
            async with asyncio.timeout(12):
                result = await agent.ainvoke(
                    {
                        "messages": [
                            {
                                "role": "user",
                                "content": state.answer,
                            }
                        ]
                    },
                    config={"recursion_limit": 6},
                )
        draft = result["messages"][-1].text.strip()
        if draft in {state.answer, "Here is what your paired records show. " + state.answer}:
            state.answer = draft
        state.paired_analysis["agent_status"] = "completed"
    except Exception as exc:
        state.paired_analysis["agent_status"] = "unavailable"
        logging.getLogger(__name__).info(
            "Optional HRV context unavailable (%s)", type(exc).__name__
        )
