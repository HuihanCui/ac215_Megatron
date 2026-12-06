"""Release gate decisions on synthetic case outcomes."""

import json
import sys
from pathlib import Path

import pytest

EVAL = Path(__file__).parents[1] / "eval"
sys.path.insert(0, str(EVAL))

from gate import baseline_from, decide, main, mcnemar_p  # noqa: E402

POLICY = json.loads((EVAL / "gate-policy.json").read_text())


def run(passed_ids, *, groups=None, latency=2.0, total=100):
    groups = groups or {}
    return [
        dict(
            id=f"case-{i:03d}",
            group=groups.get(i, "tool"),
            passed=i in passed_ids,
            latency_s=[latency],
        )
        for i in range(total)
    ]


BASE = baseline_from(run(set(range(95))), {"label": "synthetic"})


def test_exact_mcnemar_tail():
    assert mcnemar_p(0, 0) == 1.0
    assert mcnemar_p(4, 0) == 1 / 16
    assert mcnemar_p(5, 0) == 1 / 32
    assert mcnemar_p(5, 1) == pytest.approx(7 / 64)  # (C(6,5) + C(6,6)) / 2^6


def test_unchanged_run_passes():
    assert decide(run(set(range(95))), BASE, POLICY)["decision"] == "pass"


def test_a_few_flips_in_both_directions_are_noise():
    # Two regressions and two fixes: p = 11/16, the kind of change seen between reruns.
    result = decide(run(set(range(2, 97))), BASE, POLICY)
    assert (len(result["regressed"]), len(result["fixed"])) == (2, 2)
    assert result["decision"] == "pass"


def test_four_regressions_alone_are_not_yet_significant():
    result = decide(run(set(range(91))), BASE, POLICY)
    assert result["mcnemar_p"] == 1 / 16
    assert result["decision"] == "pass"


def test_five_regressions_block_the_release():
    result = decide(run(set(range(90))), BASE, POLICY)
    assert result["mcnemar_p"] == 1 / 32
    assert result["decision"] == "block"
    assert "5 regressions against 0 fixes" in result["reasons"][0]


def test_one_regression_in_a_zero_tolerance_group_blocks():
    groups = {0: "multilingual_journeys"}
    baseline = baseline_from(run(set(range(95)), groups=groups), {})
    result = decide(run(set(range(1, 95)), groups=groups), baseline, POLICY)
    assert result["decision"] == "block"
    assert "case-000" in result["reasons"][-1]


def test_missing_cases_block_even_when_everything_else_passes():
    rows = run(set(range(95)))[:-3]
    result = decide(rows, BASE, POLICY)
    assert result["missing"] == ["case-097", "case-098", "case-099"]
    assert result["decision"] == "block"


def test_pass_rate_floor_and_latency_ceiling():
    low = decide(run(set(range(85)), total=100), BASE, POLICY)
    assert any("floor" in reason for reason in low["reasons"])
    slow = decide(run(set(range(95)), latency=3.1), BASE, POLICY)
    assert slow["latency_p95_limit_s"] == pytest.approx(3.0)
    assert any("p95" in reason for reason in slow["reasons"])


def test_command_line_exit_codes_and_report(tmp_path, monkeypatch):
    monkeypatch.setitem(POLICY, "baseline", str(tmp_path / "baseline.json"))
    (tmp_path / "baseline.json").write_text(json.dumps(BASE))
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps(POLICY))
    good, bad = tmp_path / "good.jsonl", tmp_path / "bad.jsonl"
    good.write_text("\n".join(json.dumps(r) for r in run(set(range(95)))))
    bad.write_text("\n".join(json.dumps(r) for r in run(set(range(90)))))
    summary = tmp_path / "summary.md"
    assert main([str(good), "--policy", str(policy), "--summary", str(summary)]) == 0
    assert main([str(bad), "--policy", str(policy), "--output", str(tmp_path / "d.json")]) == 1
    assert "Evaluation gate: PASS" in summary.read_text()
    assert json.loads((tmp_path / "d.json").read_text())["decision"] == "block"


def test_committed_baseline_matches_the_recorded_run():
    policy = json.loads((EVAL / "gate-policy.json").read_text())
    baseline = json.loads((EVAL / policy["baseline"]).read_text())
    outcomes = baseline["cases"].values()
    assert len(baseline["cases"]) == 133
    assert sum(case["passed"] for case in outcomes) == 126
    assert baseline["latency_p95_s"] == pytest.approx(4.4555, abs=1e-3)
    # Outcomes only: no answers, failures or latencies per case.
    assert all(set(case) == {"group", "passed"} for case in outcomes)
