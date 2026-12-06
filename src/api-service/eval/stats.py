"""Pass rates and latency percentiles, each with a 95% interval, from one evaluation run.

A run of N cases already yields N latencies, so p50, p95 and their intervals cost nothing
beyond the run itself. Repeating the run answers a different question (run-to-run variation)
and multiplies the model cost; see docs/evaluation.md.

Input for the command line: JSON Lines with one object per scored case, for example
{"id": "multi-en-01", "group": "journal_multitool", "passed": true, "latency_s": 1.84,
"prompt_tokens": 5086, "completion_tokens": 107}. ``group`` and the token counts are optional.
"""

import json
import math
import random
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

Z_95 = 1.959963984540054


def percentile(values: Sequence[float], q: float) -> float:
    """Linear interpolation between order statistics (numpy's default method).

    p50 therefore equals the ordinary median, which is how the recorded medians were computed.
    """
    if not values:
        raise ValueError("percentile of an empty sample")
    if not 0 <= q <= 100:
        raise ValueError("q must be in [0, 100]")
    ordered = sorted(values)
    position = (len(ordered) - 1) * q / 100
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (position - low) * (ordered[high] - ordered[low])


def wilson_interval(passed: int, total: int, z: float = Z_95) -> tuple[float, float]:
    """Score interval for a pass rate; unlike p +/- z*se it stays informative at 0% and 100%."""
    if total <= 0 or not 0 <= passed <= total:
        raise ValueError("need 0 <= passed <= total and total > 0")
    p = passed / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    # Exact ends at 0% and 100%: floating-point error would otherwise give 0.9999999999999999.
    low = 0.0 if passed == 0 else max(0.0, centre - half)
    high = 1.0 if passed == total else min(1.0, centre + half)
    return low, high


def bootstrap_interval(
    values: Sequence[float],
    statistic: Callable[[Sequence[float]], float],
    *,
    resamples: int = 10_000,
    confidence: float = 0.95,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile bootstrap: resample cases with replacement and read the middle 95%."""
    if not values:
        raise ValueError("bootstrap of an empty sample")
    rng = random.Random(seed)
    n = len(values)
    estimates = sorted(
        statistic([values[rng.randrange(n)] for _ in range(n)]) for _ in range(resamples)
    )
    tail = (1 - confidence) / 2
    return estimates[int(tail * resamples)], estimates[math.ceil((1 - tail) * resamples) - 1]


def _latency(values: list[float], seed: int) -> dict:
    p50 = lambda sample: percentile(sample, 50)  # noqa: E731
    p95 = lambda sample: percentile(sample, 95)  # noqa: E731
    return {
        "p50_s": p50(values),
        "p50_95ci_s": bootstrap_interval(values, p50, seed=seed),
        "p95_s": p95(values),
        "p95_95ci_s": bootstrap_interval(values, p95, seed=seed),
        "max_s": max(values),
        "samples": len(values),
    }


def summarize(results: Sequence[dict], *, seed: int = 0) -> dict:
    """Aggregate scored cases.

    ``latency_s`` is one number per case or a list with one entry per request for a multi-turn
    case; the latency percentiles cover every request.
    """
    if not results:
        raise ValueError("no results")
    passed = sum(bool(r["passed"]) for r in results)
    summary = {
        "cases": len(results),
        "passed": passed,
        "pass_rate": passed / len(results),
        "pass_rate_95ci": wilson_interval(passed, len(results)),
    }
    latencies = []
    for r in results:
        value = r.get("latency_s")
        if value is not None:
            latencies += [float(v) for v in (value if isinstance(value, list) else [value])]
    if latencies:
        summary["latency"] = _latency(latencies, seed)
    for field in ("prompt_tokens", "completion_tokens"):
        counts = [r[field] for r in results if r.get(field) is not None]
        if counts:
            summary[field] = sum(counts)
    groups = sorted({r["group"] for r in results if r.get("group")})
    if groups:
        summary["groups"] = {
            name: {
                "cases": sum(r.get("group") == name for r in results),
                "passed": sum(bool(r["passed"]) for r in results if r.get("group") == name),
            }
            for name in groups
        }
    return summary


def markdown(summary: dict) -> str:
    low, high = summary["pass_rate_95ci"]
    lines = [
        "| Metric | Value | 95% interval |",
        "|---|---:|---:|",
        f"| Pass rate | {summary['passed']}/{summary['cases']} ({summary['pass_rate']:.1%}) "
        f"| {low:.1%} to {high:.1%} (Wilson) |",
    ]
    if latency := summary.get("latency"):
        for name in ("p50", "p95"):
            value, (a, b) = latency[f"{name}_s"], latency[f"{name}_95ci_s"]
            lines.append(f"| Latency {name} | {value:.2f} s | {a:.2f} to {b:.2f} s (bootstrap) |")
        lines.append(f"| Latency max | {latency['max_s']:.2f} s | |")
    for field in ("prompt_tokens", "completion_tokens"):
        if field in summary:
            lines.append(
                f"| {field.replace('_', ' ').capitalize()} (total) | {summary[field]:,} | |"
            )
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python eval/stats.py RESULTS.jsonl", file=sys.stderr)
        return 2
    rows = [json.loads(line) for line in Path(argv[1]).read_text().splitlines() if line.strip()]
    print(markdown(summarize(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
