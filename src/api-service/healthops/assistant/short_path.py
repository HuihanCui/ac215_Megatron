"""Execute confirmed history requests using scoped, deterministic tools."""

import json
import re
from decimal import Decimal

from healthops.assistant.cards import build_cards
from healthops.assistant.claims import Claim, verify_claim
from healthops.assistant.guards import scope_error
from healthops.assistant.presentation import provider_name
from healthops.timing import span


def relationship(question):
    return bool(
        re.search(
            r"relat|associat|correlat|linked|connect|cause|due to|affect|influence|"
            r"\u6709\u5173|\u76f8\u5173|\u56e0\u4e3a",
            question,
            re.I,
        )
    )


def daily_sentence(card):
    rows = [r for r in card.rows if r.quality == "value"]
    label = f"{provider_name(card.provider)} {card.metric.replace('_', ' ')}"
    if not rows:
        return f"{label}: no reliable values."
    first, last = rows[0], rows[-1]
    if len(rows) == 1:
        return f"{label}: {last.display} on {last.date}."
    if len({r.kind for r in rows}) > 1:
        return f"{label}: recording method varies; see daily values."
    change = Decimal(last.value) - Decimal(first.value)
    change = change.quantize(Decimal("0.1")).normalize()
    if not change:
        change = Decimal(0)
    peak = max(rows, key=lambda row: Decimal(row.value))
    peak_note = f" Peak {peak.display} ({peak.date})." if peak not in (first, last) else ""
    return (
        f"{label}: {first.display} ({first.date}) to {last.display} ({last.date}), "
        f"change {change:+f} {card.unit}.{peak_note}"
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
    elif len(spec.metrics) > 1 and tool == "daily_summary":
        observations = []
        for card in cards[previous_cards:]:
            rows = [r for r in card.rows if r.quality == "value"]
            if len(rows) < 2 or len({r.kind for r in rows}) != 1:
                observations.append(daily_sentence(card))
                continue
            first, last = rows[0], rows[-1]
            delta = Decimal(last.value) - Decimal(first.value)
            direction = "increased" if delta > 0 else "decreased" if delta < 0 else "was unchanged"
            label = f"{provider_name(card.provider)} {card.metric.replace('_', ' ')}"
            observations.append(
                f"{label} {direction} from {first.display} ({first.date}) "
                f"to {last.display} ({last.date})."
            )
        state.answer = " ".join(observations)
    else:
        state.answer = " ".join(
            daily_sentence(c) if c.kind == "daily_table" else claim.sentence
            for c, claim in zip(cards, state.claims)
        )
