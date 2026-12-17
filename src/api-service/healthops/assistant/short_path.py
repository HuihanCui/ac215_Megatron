"""Execute confirmed history requests using scoped, deterministic tools."""

import json
import re
from decimal import Decimal
from typing import get_args

from healthops.assistant.cards import build_cards
from healthops.assistant.claims import Claim, verify_claim
from healthops.assistant.guards import scope_error
from healthops.assistant.model import ToolCallRequest
from healthops.assistant.presentation import provider_name
from healthops.assistant.routing import _requests_reconciliation
from healthops.timing import span
from healthops.tools.contracts import ReconcileMetric


def reconciliation_call(spec, request, today):
    """Only a fully resolved, standalone, all-source request has a fixed tool plan."""
    if (
        not spec
        or spec.intent != "device_reconciliation"
        or spec.unresolved_fields
        or spec.public_topic
        or spec.condition_metric
        or spec.condition_direction
        or spec.baseline
        or request.provider is not None
        or len(spec.metrics) != 1
        or spec.metrics[0] not in get_args(ReconcileMetric)
        or not spec.window
        or spec.window.start_date != spec.window.end_date
        or spec.window.end_date > today
        or not _requests_reconciliation([{"role": "user", "content": request.question}])
    ):
        return None
    return ToolCallRequest(
        id="server-reconcile",
        name="reconcile_devices",
        arguments_json=json.dumps({"metric": spec.metrics[0], "date": str(spec.window.start_date)}),
    )


def reconciliation_finding(card):
    """Submit one evidence handle. The verifier renders the values and all warnings."""
    result = card.reconciliation
    if result["q50"] is None:
        finding = f"missing_data {card.evidence_id}"
    elif result["attribution"] is not None:
        finding = f"device_attribution {card.evidence_id}"
    else:
        # A single usable channel or an exact tie supports no device attribution.
        finding = f"value_on_date {card.evidence_id} {card.start_date}"
    return ToolCallRequest(
        id="server-finding",
        name="state_findings",
        arguments_json=json.dumps({"findings": [finding]}),
    )


def next_day(question):
    return bool(
        re.search(
            r"next day|following day|previous night|night before|"
            r"\u524d\u4e00\u665a|\u6b21\u65e5|\u7b2c\u4e8c\u5929",
            question,
            re.I,
        )
    )


def relationship(question):
    return next_day(question) or bool(
        re.search(
            r"relat|associat|correlat|linked|connect|cause|due to|affect|influence|"
            r"\u6709\u5173|\u76f8\u5173|\u56e0\u4e3a",
            question,
            re.I,
        )
    )


def daily_sentence(card):
    rows = [r for r in card.rows if r.quality == "value"]
    metric = {"hrv_rmssd": "HRV (RMSSD)", "hrv_sdnn": "HRV (SDNN)"}.get(
        card.metric, card.metric.replace("_", " ")
    )
    source = provider_name(card.provider)
    if not rows:
        origin = f" from {source}" if source else ""
        return f"There are no reliable {metric} values{origin} in this period."
    first, last = rows[0], rows[-1]
    if len(rows) == 1:
        return f"{source} recorded one {metric} value: {last.display} on {last.date}."
    if len({r.kind for r in rows}) > 1:
        return f"{source} used different methods to record your {metric}; see the daily values."
    peak = max(rows, key=lambda row: Decimal(row.value))
    low = min(rows, key=lambda row: Decimal(row.value))
    if card.metric == "sleep_duration":

        def duration(row):
            return row.display.split(" (")[0]

        if Decimal(low.value) == Decimal(peak.value):
            return f"You have been sleeping {duration(peak)} on each day recorded by {source}."
        return (
            f"You have been sleeping between {duration(low)} and {duration(peak)} "
            f"on the days recorded by {source}. Your longest recorded sleep was on {peak.date}. "
            f"Your latest was {duration(last)} on {last.date}."
        )
    change = (Decimal(last.value) - Decimal(first.value)).quantize(Decimal("0.1")).normalize()
    if Decimal(peak.value) == Decimal(low.value):
        return f"Your {metric} stayed at {last.display} on the days recorded by {source}."
    return (
        f"Your {metric} went from {first.display} ({first.date}) to {last.display} "
        f"({last.date}), change {change or Decimal(0):+f} {card.unit}. "
        f"The highest recorded by {source} was {peak.display} on {peak.date}."
    )


async def execute(core, request, user_id, state, spec):
    tool = {
        "summary": "daily_summary",
        "comparison": "period_comparison",
        "availability": "availability",
    }[spec.intent]
    previous_cards = len(build_cards(state.evidence))
    for metric in [None] if tool == "availability" else spec.metrics:
        args = spec.window.model_dump(mode="json")
        if tool == "availability" and spec.metrics:
            args["metrics"] = spec.metrics
        if metric:
            args["metric"] = metric
        if tool == "period_comparison":
            args = {
                "metric": metric,
                "baseline_start": str(spec.baseline.start_date),
                "baseline_end": str(spec.baseline.end_date),
                "current_start": args["start_date"],
                "current_end": args["end_date"],
            }
        raw = json.dumps(args)
        if len(state.records) >= core.settings.max_tool_calls:
            state.finish("budget_exceeded", "Tool budget reached.")
            return
        if scope_error(tool, raw, spec, state.semantics.timezone, request.provider):
            state.finish("tool_error", "The requested scope could not be verified.")
            return
        with span("tool_execution"):
            result = await core.toolbox.execute(
                tool, raw, user_id, state.semantics.timezone, request.provider
            )
        state.records.append(result.record)
        if result.record.status != "ok":
            state.finish("tool_error", "The data query could not be completed.")
            return
        state.evidence.append(
            dict(tool=tool, arguments=result.record.arguments, result=result.result)
        )
        state.usable_data.append(result.has_usable_data)
        if (
            len(json.dumps(state.evidence, default=str).encode())
            > core.settings.evidence_budget_bytes
        ):
            state.evidence.pop()
            state.finish("budget_exceeded", "Evidence budget reached.")
            return
    cards = build_cards(state.evidence)
    for card in cards[previous_cards:]:
        kind = {
            "daily_table": "window_summary",
            "comparison": "window_difference",
            "availability": "available_series",
        }[card.kind]
        if kind == "window_difference" and card.direction == "unavailable":
            kind = "missing_data"
        state.claims.append(verify_claim(Claim(type=kind, evidence_id=card.evidence_id), cards))
    valid = bool(cards) and all(c.valid for c in state.claims)
    state.explanation_status = "verified" if valid else "unverified"
    if not valid:
        state.answer = "Available evidence is shown below."
    else:
        state.answer = "\n\n".join(
            daily_sentence(c) if c.kind == "daily_table" else claim.sentence
            for c, claim in zip(cards[previous_cards:], state.claims[previous_cards:])
        )


async def project_reference(core, request, user_id, state):
    """Render checked project excerpts without a second model planning pass."""
    query = request.question[:300]
    result = await core.toolbox.execute(
        "lookup_reference",
        json.dumps({"query": query}),
        user_id,
        state.semantics.timezone,
        request.provider,
    )
    state.records.append(result.record)
    if result.record.status != "ok":
        state.finish("tool_error", "Project documentation could not be queried.")
        return
    state.evidence.append(
        dict(tool="lookup_reference", arguments=result.record.arguments, result=result.result)
    )
    cards = build_cards(state.evidence)
    state.claims = [
        verify_claim(Claim(type="reference", evidence_id=c.evidence_id), cards)
        for c in cards
        if c.kind == "reference"
    ]
    excerpts = [c.sentence for c in state.claims if c.valid]
    state.usable_data.append(bool(excerpts))
    state.answer = next(iter(excerpts), "") or "No supporting project documentation was found."
    state.explanation_status = "verified" if excerpts else "not_applicable"
