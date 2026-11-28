"""The version checks (synthetic-report) on a pipeline run with the scripted LLM, and the
schedule statistics the manifest records from the same function."""

import json

import pandas as pd
import yaml
from fakes import prepare_data_root, set_env

from synthesizer import cli, report

TEMPLATES = ["exam_week", "hard_workout"]


def _build(tmp_path, monkeypatch):
    data, configs = prepare_data_root(tmp_path)
    set_env(monkeypatch, data, configs, "synthetic-v0.0")
    assert cli.main() == 0
    return data


def test_schedule_summary_counts_users_without_events_and_template_reuse():
    events = pd.DataFrame(
        {
            "user_id": ["a", "a", "b"],
            "name": ["exam_week", "trip", "exam_week"],
            "duration_days": [5, 2, 5],
        }
    )
    summary = report.schedule_summary(events, ["a", "b", "c"], TEMPLATES)
    assert summary["users"] == 3 and summary["users_without_events"] == 1
    assert summary["events_total"] == 3 and summary["distinct_event_names"] == 2
    assert summary["events_per_user"]["mean"] == 1.0 and summary["events_per_user"]["max"] == 2
    assert summary["template_name_share"] == round(2 / 3, 4)
    assert summary["top_event_names"] == {"exam_week": 2, "trip": 1}
    assert summary["mean_duration_days"] == 4.0
    empty = report.schedule_summary(events.iloc[:0], [], TEMPLATES)
    assert empty["events_total"] == 0 and empty["template_name_share"] == 0.0


def test_manifest_records_schedule_statistics(tmp_path, monkeypatch):
    data = _build(tmp_path, monkeypatch)
    manifest = yaml.safe_load((data / "manifests/synthetic-v0.0.yaml").read_text())
    stats = manifest["stats"]
    # The scripted LLM answers two events (exam_week, rest_day) for every user.
    assert stats["schedules"]["events_per_user"] == {
        "mean": 2.0,
        "min": 2,
        "p10": 2.0,
        "median": 2.0,
        "p90": 2.0,
        "max": 2,
    }
    assert stats["schedules"]["distinct_event_names"] == 2
    assert stats["schedules"]["template_name_share"] == 1.0  # both names are few-shot names
    assert stats["user_days"] == 10 * 30 + sum(
        pd.read_parquet(data / "synthetic/synthetic-v0.0/users.parquet")["n_days"] - 30
    )


def test_report_summarizes_a_version_and_renders_markdown(tmp_path, monkeypatch, capsys):
    data = _build(tmp_path, monkeypatch)
    folder = data / "synthetic/synthetic-v0.0"
    manifest = yaml.safe_load((data / "manifests/synthetic-v0.0.yaml").read_text())
    summary = report.summarize(folder, manifest, ["exam_week", "rest_day"])
    assert summary["users"] == 10 and summary["users_excluded"] == 0
    assert summary["schedules"]["events_total"] == 20
    ctx = summary["context"]
    assert ctx["user_days"] == manifest["stats"]["user_days"]
    assert 0 < ctx["event_day_share"] < 0.2  # 3 event days out of 30 or 31
    assert abs(sum(ctx["stress"].values()) - 1) < 1e-6 and "high" in ctx["stress"]
    assert ctx["illness"]["share"] == 0.0
    for provider, block in summary["missingness"].items():
        assert block["user_days"] > 0
        assert all(0 <= share <= 1 for share in block["missing_day_share_by_metric"].values())
        assert "steps" in block["missing_day_share_by_metric"]
    residual = summary["device_bias"]["fitbit_resting_hr_residual"]
    assert residual["matched"] > 0 and abs(residual["mean"]) < 1.0
    assert set(summary["device_bias"]["mean_bias"]) >= {"google_health/steps", "healthkit/steps"}

    baseline = {"version": "synthetic-v0.2", "stats": manifest["stats"]}
    text = report.render_markdown(summary, baseline)
    assert text.startswith("# Checks of synthetic-v0.0")
    assert "## Schedule diversity" in text and "| exam_week | 10 |" in text
    assert "synthetic-v0.2 events per user" in text and "| google_health/steps |" in text

    out = tmp_path / "checks.md"
    raw = tmp_path / "checks.json"
    assert (
        report.main(
            [
                "--version",
                "synthetic-v0.0",
                "--data-root",
                str(data),
                "--out",
                str(out),
                "--json",
                str(raw),
            ]
        )
        == 0
    )
    assert out.read_text() == report.render_markdown(summary)
    assert json.loads(raw.read_text())["users"] == 10
    assert "wrote" in capsys.readouterr().out
    monkeypatch.delenv("SYNTHETIC_DATA_VERSION", raising=False)
    assert report.main(["--version", "synthetic-v0.0", "--data-root", str(data)]) == 0
    assert "# Checks of synthetic-v0.0" in capsys.readouterr().out
