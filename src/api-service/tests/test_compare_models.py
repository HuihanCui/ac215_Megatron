"""The model comparison table: list-price cost per 1,000 requests and comparable runs only."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).parents[1] / "eval"))

import compare_models  # noqa: E402
from stats import summarize  # noqa: E402

PRICES = {
    "source": "synthetic test prices",
    "per_million_tokens": {"hosted/model": {"input": 1.0, "output": 10.0}},
}


def run(tmp_path, name, model, backend, rows, thinking=None):
    path = tmp_path / name
    path.mkdir()
    (path / "cases.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    summary = summarize(rows) | {"model": model, "backend": backend, "thinking": thinking}
    (path / "summary.json").write_text(json.dumps(summary))
    return path


def rows(passed):
    return [
        {
            "id": f"case-{i}",
            "group": "a" if i < 2 else "b",
            "passed": i < passed,
            "latency_s": [1.0, 2.0],  # two requests per case
            "prompt_tokens": 1000,
            "completion_tokens": 100,
        }
        for i in range(4)
    ]


def test_cost_uses_mean_tokens_per_request_and_list_prices(tmp_path, capsys):
    hosted = run(tmp_path, "hosted", "hosted/model", "vertex", rows(3))
    local = run(tmp_path, "local", "qwen3:8b", "ollama", rows(2), thinking="false")
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps(PRICES))
    assert compare_models.main([str(hosted), str(local), "--prices", str(prices)]) == 0
    out = capsys.readouterr().out
    # 4 cases x 1,000 input and 100 output tokens over 8 requests: 500 in, 50 out per request.
    # (500 x $1 + 50 x $10) / 1e6 = $0.001 per request, $1.00 per 1,000 requests.
    assert "| hosted/model | vertex | 3/4 | 75.0%" in out
    assert "| 500 / 50 | $1.00 |" in out
    assert "| qwen3:8b (thinking off) | ollama | 2/4 | 50.0%" in out and "local hardware" in out
    assert "| a | 2/2 | 2/2 |" in out and "| b | 1/2 | 0/2 |" in out


def test_runs_over_different_cases_are_refused(tmp_path, capsys):
    full = run(tmp_path, "full", "hosted/model", "vertex", rows(3))
    partial = run(tmp_path, "partial", "qwen3:8b", "ollama", rows(3)[:2])
    assert compare_models.main([str(full), str(partial)]) == 2
    assert "not comparable" in capsys.readouterr().err
