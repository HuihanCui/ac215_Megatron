"""Within-source descriptive metric comparisons, scoped to returned cards."""

import asyncio
import logging
from datetime import date, timedelta
from itertools import combinations
from statistics import StatisticsError, correlation

from deepagents import create_deep_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_google_genai import ChatGoogleGenerativeAI

from healthops.assistant.cards import build_cards
from healthops.assistant.presentation import provider_name
from healthops.timing import span


def pair_cards(cards, next_day=False):
    """Compare distinct metrics from one channel, at most one observation per date."""
    result = []
    daily = [card for card in cards if card.kind == "daily_table"]
    for x, y in combinations(daily, 2):
        if x.provider != y.provider or x.metric == y.metric:
            continue
        if y.metric == "sleep_duration":
            x, y = y, x
        if next_day and x.metric != "sleep_duration":
            continue

        def observations(card):
            rows = {}
            for row in card.rows:
                key = date.fromisoformat(str(row.date))
                if key in rows:
                    rows[key] = None
                else:
                    rows[key] = row if row.quality == "value" else None
            return {key: row for key, row in rows.items() if row is not None}

        left, right = observations(x), observations(y)
        points, kinds = [], set()
        for day, row in sorted(left.items()):
            other_day = day + timedelta(days=int(next_day))
            other = right.get(other_day)
            if other is None:
                continue
            points.append(
                dict(
                    date=str(day),
                    y_date=str(other_day),
                    x=float(row.value) / (3600 if x.unit == "s" else 1),
                    y=float(other.value) / (3600 if y.unit == "s" else 1),
                )
            )
            kinds.add((row.kind, other.kind))
        r = None
        if len(points) >= 3 and len(kinds) == 1:
            try:
                r = round(correlation([p["x"] for p in points], [p["y"] for p in points]), 2)
            except StatisticsError:
                pass
        result.append(
            dict(
                provider=x.provider,
                metric=y.metric,
                x_metric=x.metric,
                y_metric=y.metric,
                x_unit="h" if x.unit == "s" else x.unit,
                y_unit="h" if y.unit == "s" else y.unit,
                points=points,
                r=r,
                window_days=len({str(row.date) for row in x.rows + y.rows}),
                x_days=len(left),
                y_days=len(right),
                alignment="next_day" if next_day else "same_day",
                evidence_ids=[x.evidence_id, y.evidence_id],
            )
        )
    return result


class DomainToolsOnly(AgentMiddleware):
    def __init__(self, tool_budget):
        self.tool_budget = tool_budget
        self.model_budget = 3

    async def awrap_model_call(self, request, handler):
        if self.model_budget <= 0:
            raise ValueError("Model budget reached")
        self.model_budget -= 1
        tools = [t for t in request.tools if getattr(t, "name", "") in {"paired_records"}]
        return await handler(request.override(tools=tools))

    async def awrap_tool_call(self, request, handler):
        if request.tool_call["name"] not in {
            "paired_records",
        }:
            raise ValueError("Unsupported analysis tool")
        if self.tool_budget <= 0:
            raise ValueError("Tool budget reached")
        self.tool_budget -= 1
        return await handler(request)


async def explain_pairs(core, state, next_day=False):
    pairs = pair_cards(build_cards(state.evidence), next_day)
    state.paired_analysis = {"series": pairs, "reference": None, "agent_status": "not_run"}
    summaries = []
    for series in pairs:
        count = len(series["points"])
        r = series["r"]
        provider = provider_name(series["provider"])
        x = series["x_metric"].replace("_", " ")
        y = series["y_metric"].replace("_", " ")
        label = f"{provider} {x} and {y}"
        if not count:
            detail = "there were no dates with both measurements"
        elif r is None:
            points = series["points"]
            x_values = [point["x"] for point in points]
            y_values = [point["y"] for point in points]
            detail = (
                f"{x} ranged from {min(x_values):g} to {max(x_values):g} {series['x_unit']} and "
                f"{y} from {min(y_values):g} to {max(y_values):g} {series['y_unit']}. "
                "These observations do not support a correlation estimate"
            )
            if count > 1:
                constant = [
                    name for name, values in ((x, x_values), (y, y_values)) if len(set(values)) == 1
                ]
                if constant:
                    detail += "; " + " and ".join(constant) + " stayed constant"
        else:
            if abs(r) < 0.2:
                pattern = "there was little apparent linear relationship"
            elif r > 0:
                pattern = f"higher {x} tended to coincide with higher {y}"
            else:
                pattern = f"higher {x} tended to coincide with lower {y}"
            detail = f"{pattern} (Pearson r = {r:.2f})"
            if count < 7:
                detail += (
                    ". With so few observations, one day can change this pattern substantially"
                )
        summaries.append(f"Across {count} paired days in your {label} records, {detail}.")
    state.answer = " ".join(summaries) or "No comparable same-source records for these metrics."
    if next_day:
        state.answer += " Each sleep date is paired with the following local date."
    state.answer += " These observations cannot establish cause."
    if state.request_spec.baseline:
        baseline = [c for c in build_cards(state.evidence) if c.kind == "comparison"]
        for card in baseline:
            state.answer += f" {card.provider} {card.metric} versus baseline: {card.direction}."

    if not pairs:
        return

    def paired_records() -> str:
        """Inspect pair counts and descriptive association for the confirmed window."""
        return state.answer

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
            tools=[paired_records],
            middleware=[
                DomainToolsOnly(max(0, min(core.settings.max_tool_calls, 6) - len(state.records)))
            ],
            system_prompt=(
                "Write the answer by copying the supplied verified findings verbatim. "
                "Optionally introduce them with: Here is what your paired records show. "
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
            state.paired_analysis["writer_status"] = "used"
        else:
            state.paired_analysis["writer_status"] = "fallback"
        state.paired_analysis["agent_status"] = "completed"
    except Exception as exc:
        state.paired_analysis["agent_status"] = "unavailable"
        logging.getLogger(__name__).info("Paired writer unavailable (%s)", type(exc).__name__)
