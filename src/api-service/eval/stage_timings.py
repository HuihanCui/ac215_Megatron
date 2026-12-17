"""Content-free stage diagnostics. Nested stages are not additive or used by the gate."""

import math
from collections import Counter, defaultdict

from eval.stats import percentile

ASK_STAGES = (
    "authentication",
    "rate_limit",
    "conversation_load",
    "conversation_save",
    "journal_intake",
    "vertex_auth",
    "router_queue",
    "router",
    "execution_queue",
    "tool_model",
    "repair_model",
    "tool_execution",
    "verification",
    "conditional_agent",
    "conditional_model",
    "public_knowledge",
    "writer",
    "editor",
)
AGENT_STATUSES = ("completed", "partial", "fallback", "unavailable", "not_run")


def _safe_spans(timing):
    for span in timing.get("spans", []):
        stage, duration, outcome = span.get("stage"), span.get("duration_ms"), span.get("outcome")
        if (
            stage in ASK_STAGES
            and type(duration) in (int, float)
            and math.isfinite(duration)
            and duration >= 0
            and outcome in ("ok", "cancelled", "timeout", "error")
        ):
            yield dict(stage=stage, duration_ms=duration, outcome=outcome)


def stage_timings(status_code, body):
    """Keep per-request timings without model names, identifiers or messages."""
    agent = (body.get("paired_analysis") or {}).get("agent_status")
    return dict(
        http_status=status_code,
        agent_status=agent if agent in AGENT_STATUSES else None,
        spans=list(_safe_spans(body.get("timing") or {})),
    )


def summarize_stages(rows):
    """One sample per invocation, including retries, cancellations and timeouts.

    conditional_agent includes its conditional_model turns and tool calls. Reapply
    the allowlist at export so even edited local rows cannot introduce dynamic labels.
    """
    agents = Counter()
    durations = defaultdict(list)
    outcomes = defaultdict(Counter)
    for row in rows:
        for timing in row.get("stage_timings", []):
            agent = timing.get("agent_status")
            if agent in AGENT_STATUSES:
                agents[agent] += 1
            for span in _safe_spans(timing):
                stage = span["stage"]
                durations[stage].append(span["duration_ms"])
                outcomes[stage][span["outcome"]] += 1

    stages = {
        stage: {
            "count": len(values),
            "p50_ms": percentile(values, 50),
            "p95_ms": percentile(values, 95),
            "timeout": outcomes[stage]["timeout"],
            "error": outcomes[stage]["error"],
            "cancelled": outcomes[stage]["cancelled"],
        }
        for stage, values in sorted(durations.items())
    }
    return {"stages": stages, "agent_status": dict(agents)}
