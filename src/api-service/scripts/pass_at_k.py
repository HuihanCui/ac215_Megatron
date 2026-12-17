"""Measure case-level reliability across exactly k full scripts/eval_live.py runs.

    uv run python scripts/pass_at_k.py .local/eval/repeat/run-{1..5}

Use a fresh directory and synthetic accounts for each independent run. With k trials per
case, pass@k counts cases passing at least once, and pass^k counts cases passing every time.
Each journey contributes one verdict per run regardless of the number of HTTP requests.
These are the existing live graders' outcomes; they do not measure prose consistency.
The report excludes answers, error text and prompts.
"""

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

EVAL = Path(__file__).resolve().parents[1] / "eval"
LABELS = (
    "revision",
    "backend",
    "model",
    "prompt_version",
    "router_version",
    "writer_backend",
    "writer_model",
)
CONFIG = (*LABELS, "thinking", "narrative_enabled", "narrative_timeout_seconds")


def case_manifest() -> dict[str, str]:
    """Use only the release bank's IDs and groups, never its historical scores."""
    policy = json.loads((EVAL / "gate-policy.json").read_text())
    baseline = json.loads((EVAL / policy["baseline"]).read_text())
    return {key: case["group"] for key, case in baseline["cases"].items()}


def load_run(path: Path, expected: dict[str, str]) -> tuple[dict, datetime, dict[str, bool]]:
    summary = json.loads((path / "summary.json").read_text())
    if not isinstance(summary, dict) or not all(
        isinstance(summary.get(key), str) and summary[key].strip() for key in LABELS
    ):
        raise ValueError(f"{path}: incomplete model or revision metadata")
    timeout = summary.get("narrative_timeout_seconds")
    if (
        not isinstance(summary.get("narrative_enabled"), bool)
        or type(timeout) not in (int, float)
        or not 0 < timeout <= 1200
    ):
        raise ValueError(f"{path}: incomplete writer metadata")
    if (
        "+uncommitted" in summary["revision"]
        or summary.get("thinking", "") not in (None, "false", "true")
        or summary.get("selection", "") is not None
        or summary.get("excluded") != []
        or summary.get("cases_in_banks") != len(expected)
        or summary.get("cases") != len(expected)
    ):
        raise ValueError(f"{path}: expected a full live run at a clean revision")
    started = datetime.fromisoformat(str(summary.get("started_at")))
    if started.tzinfo is None:
        raise ValueError(f"{path}: missing timestamp offset")
    outcomes = {}
    for n, line in enumerate((path / "cases.jsonl").read_text().splitlines(), 1):
        row = json.loads(line)
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or key not in expected or row.get("group") != expected[key]:
            raise ValueError(f"{path}: unknown case or wrong group on row {n}")
        if key in outcomes:
            raise ValueError(f"{path}: duplicate case {key}")
        if not isinstance(row.get("passed"), bool):
            raise ValueError(f"{path}: missing or non-boolean outcome for {key}")
        outcomes[key] = row["passed"]
    if outcomes.keys() != expected.keys():
        raise ValueError(f"{path}: missing cases from the release bank")
    if summary.get("passed") != sum(outcomes.values()):
        raise ValueError(f"{path}: pass count disagrees with summary")
    return {key: summary[key] for key in CONFIG}, started, outcomes


def metrics(counts: list[int], k: int) -> dict:
    """One count of successes per case; denominator is the number of cases."""
    n = len(counts)
    hist = Counter(counts)
    return {
        "cases": n,
        "trials": n * k,
        "passed_trials": sum(counts),
        "mean_pass_rate": sum(counts) / (n * k),
        f"pass@{k}": {"count": n - hist[0], "rate": (n - hist[0]) / n},
        f"pass^{k}": {"count": hist[k], "rate": hist[k] / n},
        "mixed_cases": n - hist[0] - hist[k],
        "cases_by_pass_count": {str(i): hist[i] for i in range(k + 1)},
    }


def aggregate(paths: list[Path], k: int = 5) -> dict:
    if k < 1 or len(paths) != k:
        raise ValueError(f"expected exactly {k} independent runs, got {len(paths)}")
    expected = case_manifest()
    runs = {}
    config = None
    for path in paths:
        settings, started, outcomes = load_run(path, expected)
        if config is not None and settings != config:
            raise ValueError(f"{path}: inconsistent model, settings or revision")
        if started in runs:
            raise ValueError(f"{path}: duplicate run timestamp")
        config = settings
        runs[started] = outcomes
    counts = {key: sum(run[key] for run in runs.values()) for key in sorted(expected)}
    return {
        "configuration": config,
        "k": k,
        "runs": [
            {"started_at": time.isoformat(), "passed": sum(run.values())}
            for time, run in sorted(runs.items())
        ],
        "overall": metrics(list(counts.values()), k),
        "groups": {
            group: metrics([n for key, n in counts.items() if expected[key] == group], k)
            for group in sorted(set(expected.values()))
        },
        "never_passed": [key for key, n in counts.items() if n == 0],
        "mixed_pass_counts": {key: n for key, n in counts.items() if 0 < n < k},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+", help="full eval_live output directories")
    parser.add_argument("--k", type=int, default=5, help="required independent runs (default: 5)")
    args = parser.parse_args(argv)
    try:
        report = aggregate(args.runs, args.k)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
