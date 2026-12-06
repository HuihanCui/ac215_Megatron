import json

import pytest

from eval.stats import bootstrap_interval, main, markdown, percentile, summarize, wilson_interval


def test_interpolated_percentiles_match_the_recorded_medians():
    import statistics

    values = list(range(1, 101))
    assert percentile(values, 50) == statistics.median(values) == 50.5
    assert percentile(values, 95) == pytest.approx(95.05)
    assert percentile(values, 100) == 100
    # With 123 cases, p95 lies between the 116th and 117th fastest requests.
    assert percentile(list(range(1, 124)), 95) == pytest.approx(116.9)
    assert percentile([3.0], 95) == 3.0
    # The six Qwen latencies of 2026-11-26 give the recorded 8.535 s median.
    qwen = [8.294, 8.812, 8.249, 8.827, 8.238, 8.776]
    assert percentile(qwen, 50) == pytest.approx(8.535)
    with pytest.raises(ValueError):
        percentile([], 50)


def test_wilson_interval_stays_honest_at_a_perfect_score():
    low, high = wilson_interval(123, 123)
    # 123/123 is compatible with a true pass rate as low as about 97%.
    assert high == 1.0
    assert low == pytest.approx(123 / (123 + 1.959963984540054**2))
    assert round(low, 3) == 0.970
    low, high = wilson_interval(0, 10)
    assert low == 0.0 and 0.27 < high < 0.29
    low, high = wilson_interval(80, 93)
    assert low < 80 / 93 < high
    with pytest.raises(ValueError):
        wilson_interval(5, 4)


def test_bootstrap_interval_is_reproducible_and_brackets_the_estimate():
    values = [1.2, 1.4, 1.5, 1.6, 1.7, 1.7, 1.8, 2.0, 2.4, 9.0]
    median = lambda sample: percentile(sample, 50)  # noqa: E731
    first = bootstrap_interval(values, median, resamples=2000, seed=7)
    assert first == bootstrap_interval(values, median, resamples=2000, seed=7)
    assert first[0] <= median(values) <= first[1]
    assert bootstrap_interval([2.0] * 20, median, resamples=200) == (2.0, 2.0)


def test_summary_counts_groups_tokens_and_latency():
    rows = [
        dict(group="journal", passed=True, latency_s=1.5, prompt_tokens=100, completion_tokens=10),
        dict(group="journal", passed=False, latency_s=2.5, prompt_tokens=120, completion_tokens=12),
        dict(group="journeys", passed=True, latency_s=None),
    ]
    summary = summarize(rows)
    assert (summary["cases"], summary["passed"]) == (3, 2)
    assert summary["latency"]["samples"] == 2
    assert summary["latency"]["p50_s"] == 2.0
    assert summary["prompt_tokens"] == 220
    assert summary["groups"] == {
        "journal": {"cases": 2, "passed": 1},
        "journeys": {"cases": 1, "passed": 1},
    }
    table = markdown(summary)
    assert "| Pass rate | 2/3 (66.7%) |" in table
    assert "Latency p95" in table


def test_multi_turn_cases_contribute_one_latency_per_request():
    rows = [
        dict(group="journeys", passed=True, latency_s=[1.0, 3.0]),
        dict(group="journal", passed=True, latency_s=2.0),
    ]
    summary = summarize(rows)
    assert summary["cases"] == 2
    assert summary["latency"]["samples"] == 3
    assert summary["latency"]["p50_s"] == 2.0


def test_command_line_reads_json_lines(tmp_path, capsys):
    path = tmp_path / "results.jsonl"
    path.write_text("\n".join(json.dumps(dict(passed=True, latency_s=s)) for s in (1.0, 2.0)))
    assert main(["stats.py", str(path)]) == 0
    assert "| Pass rate | 2/2 (100.0%) |" in capsys.readouterr().out
    assert main(["stats.py"]) == 2
