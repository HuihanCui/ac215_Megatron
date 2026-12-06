"""Release gate: compare a live evaluation run with the committed baseline, case by case.

A release is blocked when any rule in ``gate-policy.json`` fails:

- a baseline case is missing from the run (cases cannot be dropped silently);
- the pass rate falls below the floor;
- paired regressions are significant: among cases whose outcome changed, regressions
  (baseline pass, now fail) outnumber fixes beyond chance, by an exact one-sided McNemar test;
- any case regresses in a zero-tolerance group (journeys that write journal entries);
- request latency p95 exceeds the baseline p95 by more than the allowed ratio.

The paired test matters because the same 133 cases run each time: a run-to-run flip of one
or two cases is expected from model nondeterminism, while a cluster of new failures is not.

    uv run python eval/gate.py RUN/cases.jsonl                  # decide; exit 1 blocks
    uv run python eval/gate.py RUN/cases.jsonl --write-baseline PATH
"""

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stats import percentile  # noqa: E402

HERE = Path(__file__).resolve().parent
POLICY = HERE / "gate-policy.json"


def mcnemar_p(regressions: int, fixes: int) -> float:
    """One-sided exact McNemar p-value: P(X >= regressions), X ~ Binomial(changed, 1/2)."""
    changed = regressions + fixes
    if changed == 0:
        return 1.0
    tail = sum(math.comb(changed, k) for k in range(regressions, changed + 1))
    return tail / 2**changed


def latencies(rows: list[dict]) -> list[float]:
    values = []
    for row in rows:
        value = row.get("latency_s")
        if value is not None:
            values += [float(v) for v in (value if isinstance(value, list) else [value])]
    return values


def baseline_from(rows: list[dict], source: dict) -> dict:
    """A baseline holds outcomes per case and the latency p95, never answers or failures."""
    return {
        **source,
        "pass_rate": sum(bool(r["passed"]) for r in rows) / len(rows),
        "latency_p95_s": round(percentile(latencies(rows), 95), 4),
        "cases": {r["id"]: {"group": r["group"], "passed": bool(r["passed"])} for r in rows},
    }


def decide(rows: list[dict], baseline: dict, policy: dict) -> dict:
    run = {r["id"]: r for r in rows}
    base = baseline["cases"]
    missing = sorted(set(base) - set(run))
    regressed = sorted(
        i for i, b in base.items() if b["passed"] and i in run and not run[i]["passed"]
    )
    fixed = sorted(i for i, b in base.items() if not b["passed"] and i in run and run[i]["passed"])
    passed = sum(bool(r["passed"]) for r in rows)
    rate = passed / len(rows) if rows else 0.0
    p_value = mcnemar_p(len(regressed), len(fixed))
    p95 = percentile(latencies(rows), 95) if latencies(rows) else None
    p95_limit = baseline["latency_p95_s"] * policy["max_p95_ratio"]
    protected = [i for i in regressed if base[i]["group"] in policy["zero_regression_groups"]]
    reasons = []
    if missing:
        reasons.append(f"{len(missing)} baseline cases did not run")
    if rate < policy["min_pass_rate"]:
        reasons.append(f"pass rate {rate:.1%} is below the {policy['min_pass_rate']:.0%} floor")
    if p_value < policy["max_regression_p"]:
        reasons.append(
            f"{len(regressed)} regressions against {len(fixed)} fixes "
            f"(one-sided McNemar p = {p_value:.3f})"
        )
    if protected:
        reasons.append(f"regression in a zero-tolerance group: {', '.join(protected)}")
    if p95 is None or p95 > p95_limit:
        reasons.append(
            "no latency recorded" if p95 is None else f"p95 {p95:.2f} s exceeds {p95_limit:.2f} s"
        )
    return {
        "decision": "block" if reasons else "pass",
        "reasons": reasons,
        "cases": len(rows),
        "passed": passed,
        "pass_rate": rate,
        "baseline_pass_rate": baseline["pass_rate"],
        "regressed": regressed,
        "fixed": fixed,
        "missing": missing,
        "mcnemar_p": p_value,
        "latency_p95_s": p95,
        "latency_p95_limit_s": p95_limit,
        "baseline": baseline.get("label"),
    }


def report(result: dict) -> str:
    lines = [
        f"### Evaluation gate: {result['decision'].upper()}",
        "",
        "| Check | Value |",
        "|---|---|",
        f"| Pass rate | {result['passed']}/{result['cases']} ({result['pass_rate']:.1%}); "
        f"baseline {result['baseline_pass_rate']:.1%} |",
        f"| Paired changes | {len(result['regressed'])} regressed, {len(result['fixed'])} fixed; "
        f"McNemar p = {result['mcnemar_p']:.3f} |",
        f"| Latency p95 | {result['latency_p95_s'] or 0:.2f} s "
        f"(limit {result['latency_p95_limit_s']:.2f} s) |",
        f"| Missing cases | {len(result['missing'])} |",
    ]
    if result["regressed"]:
        lines += ["", "Regressed: " + ", ".join(f"`{i}`" for i in result["regressed"])]
    if result["fixed"]:
        lines += ["", "Fixed: " + ", ".join(f"`{i}`" for i in result["fixed"])]
    lines += [""] + [f"- {reason}" for reason in result["reasons"]]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="cases.jsonl written by scripts/eval_live.py")
    parser.add_argument("--policy", type=Path, default=POLICY)
    parser.add_argument("--summary", type=Path, help="append the Markdown report here")
    parser.add_argument("--output", type=Path, help="write the decision as JSON here")
    parser.add_argument("--write-baseline", type=Path, help="save this run as a baseline")
    parser.add_argument("--label", default="", help="label stored in a written baseline")
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in args.results.read_text().splitlines() if line.strip()]
    if args.write_baseline:
        baseline = baseline_from(rows, {"label": args.label})
        args.write_baseline.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")
        return 0
    policy = json.loads(args.policy.read_text())
    baseline = json.loads((HERE / policy["baseline"]).read_text())
    result = decide(rows, baseline, policy)
    text = report(result)
    print(text)
    if args.summary:
        with args.summary.open("a") as summary:
            summary.write(text + "\n")
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    return 0 if result["decision"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
