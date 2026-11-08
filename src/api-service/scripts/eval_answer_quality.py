"""Writer-only real-model probe on the committed synthetic set; no DB or real accounts.

Basic-check acceptance is reported separately from the unscored manual quality rubric.
Raw outputs stay in the service's ignored .local/eval directory.
"""

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from healthops.assistant.cards import Card
from healthops.assistant.model import ModelError, OllamaChatModel
from healthops.assistant.narrative import PROMPT_VERSION, messages, packet, qualifications, validate

ROOT = Path(__file__).resolve().parents[1]


async def run(base_url):
    cases = [
        json.loads(line)
        for line in (ROOT / "eval/answer_quality.synthetic.jsonl").read_text().splitlines()
    ]
    assert cases and all(c["data_kind"] == "synthetic" for c in cases)
    model = OllamaChatModel(
        base_url,
        "qwen3:8b",
        prompt_version=PROMPT_VERSION,
        thinking=False,
        timeout_seconds=30,
        max_output_tokens=800,
    )
    await model.describe()
    folder = (
        ROOT / ".local/eval" / ("answer-quality-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"))
    )
    folder.mkdir(parents=True, exist_ok=False)
    results = []
    for case in cases:
        cards = [Card.model_validate(c) for c in case["cards"]]
        facts = packet(cards, case["today"])
        started = time.monotonic()
        raw = None
        try:
            turn = await model.complete(messages(case["question"], facts, case["language"]), [])
            raw = turn.text
            answer, reason = validate(turn, facts)
        except ModelError as exc:
            answer, reason = None, type(exc).__name__
        if answer:
            answer += " " + " ".join(qualifications(cards, case["language"]))
        item = {
            "id": case["id"],
            "seconds": round(time.monotonic() - started, 2),
            "basic_checks_passed": answer is not None,
            "reason": reason,
            "answer": answer,
            "raw_model_output": raw,
            "manual_rubric": case["manual_rubric"],
            "manual_quality_result": "not_reviewed",
        }
        results.append(item)
        print(
            json.dumps({k: item[k] for k in ("id", "seconds", "basic_checks_passed", "reason")}),
            flush=True,
        )
        (folder / "results.json").write_text(
            json.dumps(
                {
                    "model": model.info.model_dump(),
                    "scope": "writer_only_not_router_or_tool_calling",
                    "results": results,
                },
                indent=2,
            )
        )
    print(f"Saved private results: {folder}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-url", required=True)
    args = parser.parse_args()
    asyncio.run(run(args.model_url))
