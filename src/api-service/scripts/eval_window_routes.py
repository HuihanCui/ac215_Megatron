"""Opt-in live routing regression; synthetic questions only, no account or database access.

Run inside api-service: uv run python scripts/eval_window_routes.py
This measures the real router; scripted unit tests only cover validation after intent selection.
"""

import argparse
import asyncio
import json
from datetime import date
from pathlib import Path

from healthops.assistant.model import OllamaChatModel
from healthops.assistant.routing import route
from healthops.assistant.time_semantics import resolve

CASES = [
    (
        "How did my resting heart rate change from 2026-11-18 to 2026-11-24?",
        "ready",
        "summary",
        [],
    ),
    ("Show the trend in my steps over the past 7 days.", "ready", "summary", []),
    (
        "Compare my resting heart rate this week with an earlier period.",
        "needs_clarification",
        "comparison",
        ["baseline"],
    ),
    (
        "Compare my resting heart rate from 2026-11-18 to 2026-11-24 "
        "against 2026-11-11 to 2026-11-17.",
        "ready",
        "comparison",
        [],
    ),
    (
        "How did my resting heart rate change recently?",
        "needs_clarification",
        "summary",
        ["time_range"],
    ),
    (
        "\u6211\u57282026-11-18\u52302026-11-24\u7684\u9759\u606f\u5fc3\u7387"
        "\u662f\u600e\u6837\u53d8\u5316\u7684\uff1f",
        "ready",
        "summary",
        [],
    ),
]


async def evaluate(args):
    model = OllamaChatModel(
        args.base_url, args.model, prompt_version="window-route-regression", thinking=False
    )
    results = []
    semantics = resolve("America/New_York", date(2026, 11, 25))
    for question, expected_decision, expected_intent, missing in CASES:
        decision, spec, _ = await route(model, [{"role": "user", "content": question}], semantics)
        passed = (decision, spec.intent, spec.unresolved_fields) == (
            expected_decision,
            expected_intent,
            missing,
        )
        results.append(
            {
                "question": question,
                "expected": [expected_decision, expected_intent, missing],
                "decision": decision,
                "spec": spec.model_dump(mode="json"),
                "passed": passed,
            }
        )
        print(f"Case {len(results)}: {'PASS' if passed else 'FAIL'}", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"model": args.model, "results": results}, indent=2) + "\n")
    return all(row["passed"] for row in results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--output", type=Path, default=Path(".local/eval/window-routes.json"))
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(evaluate(args)) else 1)


if __name__ == "__main__":
    main()
