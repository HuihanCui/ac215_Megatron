"""Compare live evaluation runs of different models on the same cases.

Each argument is an output directory of scripts/eval_live.py (summary.json and cases.jsonl).
The table reports, per model: pass rate with its Wilson 95% interval, request latency p50 and
p95, tokens per request and the list-price cost of 1,000 requests from eval/model-prices.json
(local models have no per-token price). A second table gives the pass count per case group.

    uv run python scripts/compare_models.py .local/eval/model-a .local/eval/model-b

Only comparable runs belong in one table: the same cases, revision and settings apart from
the model. The script refuses runs whose case sets differ.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "eval/model-prices.json"


def load(run: Path) -> dict:
    summary = json.loads((run / "summary.json").read_text())
    cases = [json.loads(line) for line in (run / "cases.jsonl").read_text().splitlines()]
    return summary | {"case_ids": sorted(c["id"] for c in cases), "run": run.name}


def label(run: dict) -> str:
    """The model name, plus the reasoning setting when the run changed it."""
    thinking = run.get("thinking")
    return run["model"] + {"false": " (thinking off)", "true": " (thinking on)"}.get(thinking, "")


def cost_per_thousand(summary: dict, prices: dict) -> float | None:
    """List-price cost of 1,000 requests at this run's mean tokens per request."""
    price = prices["per_million_tokens"].get(summary["model"])
    requests = summary.get("latency", {}).get("samples")
    if price is None or not requests:
        return None
    dollars = (
        summary.get("prompt_tokens", 0) * price["input"]
        + summary.get("completion_tokens", 0) * price["output"]
    ) / 1e6
    return dollars / requests * 1000


def table(runs: list[dict], prices: dict) -> str:
    lines = [
        "| Model | Backend | Passed | Pass rate (Wilson 95%) | p50 | p95 "
        "| Tokens in/out per request | Cost per 1,000 requests |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for run in runs:
        low, high = run["pass_rate_95ci"]
        latency = run.get("latency", {})
        requests = latency.get("samples") or 0
        tokens = (
            f"{run.get('prompt_tokens', 0) / requests:,.0f} / "
            f"{run.get('completion_tokens', 0) / requests:,.0f}"
            if requests
            else "n/a"
        )
        cost = cost_per_thousand(run, prices)
        if cost is not None:
            price = f"${cost:.2f}"
        elif run["backend"] in ("ollama", "vllm", "openai_compatible"):
            price = "local hardware"
        else:
            price = "no price"
        p50 = f"{latency['p50_s']:.2f} s" if latency else "n/a"
        p95 = f"{latency['p95_s']:.2f} s" if latency else "n/a"
        lines.append(
            f"| {label(run)} | {run['backend']} | {run['passed']}/{run['cases']} "
            f"| {run['pass_rate']:.1%} ({low:.1%} to {high:.1%}) | {p50} | {p95} | {tokens} "
            f"| {price} |"
        )
    return "\n".join(lines)


def group_table(runs: list[dict]) -> str:
    groups = sorted({g for run in runs for g in run.get("groups", {})})
    lines = [
        "| Group | " + " | ".join(label(run) for run in runs) + " |",
        "|---|" + "---:|" * len(runs),
    ]
    for group in groups:
        cells = []
        for run in runs:
            counts = run.get("groups", {}).get(group)
            cells.append(f"{counts['passed']}/{counts['cases']}" if counts else "n/a")
        lines.append(f"| {group} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--prices", type=Path, default=PRICES)
    args = parser.parse_args(argv)
    runs = [load(path) for path in args.runs]
    if len({tuple(run["case_ids"]) for run in runs}) != 1:
        print("The runs did not score the same cases; they are not comparable.", file=sys.stderr)
        return 2
    prices = json.loads(args.prices.read_text())
    print(table(runs, prices))
    print()
    print(group_table(runs))
    print()
    print(f"Prices: {prices['source']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
