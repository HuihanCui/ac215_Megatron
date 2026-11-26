"""The whole container entry point on a tiny synthetic raw version under a temporary DATA_ROOT."""

import numpy as np
import pandas as pd
import pytest
import yaml
from scipy.io import savemat
from test_nethealth import ACTIVITY, SLEEP

from processor import cli, versioning
from processor.schema import COLUMNS, validate

RAW, OUT = "raw-v9", "canonical-v9.1"


@pytest.fixture
def raw_version(tmp_path, monkeypatch):
    """A raw version with one NetHealth export and one BIDSleep night, plus its manifest."""
    monkeypatch.setenv("DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("INPUT_DATA_VERSION", RAW)
    monkeypatch.setenv("OUTPUT_DATA_VERSION", OUT)
    raw = versioning.version_dir(RAW)
    (raw / "nethealth").mkdir(parents=True)
    (raw / "nethealth" / cli.nethealth.ACTIVITY_FILE).write_text(ACTIVITY)
    (raw / "nethealth" / cli.nethealth.SLEEP_FILE).write_text(SLEEP)
    night = raw / "bidsleep" / "Bidslab01" / "1"
    night.mkdir(parents=True)
    (night / "hr.csv").write_text("1710034200,60\n1710034205,62\n")
    savemat(
        night / "labels.mat",
        {"recStart": np.array(["2024-03-10 01:30:00"]), "expert_label": np.array([1, 2, 0])},
    )
    (raw / "bidsleep" / "SHA256SUMS.txt").write_text(
        f"{'0' * 64}  Bidslab01/1/hr.csv\n{'0' * 64}  Bidslab01/1/labels.mat\n"
    )
    versioning.write_manifest(RAW, "data-collector", "test raw version")
    return raw


def test_main_builds_the_canonical_version_once(raw_version):
    assert cli.main() == 0
    out = versioning.version_dir(OUT)
    nethealth = pd.read_parquet(out / "nethealth.parquet")
    bidsleep = pd.read_parquet(out / "bidsleep.parquet")
    assert list(nethealth.columns) == COLUMNS and list(bidsleep.columns) == COLUMNS
    assert set(nethealth["provider"]) == {"google_health"}
    assert set(bidsleep["provider"]) == {"healthkit"}
    assert set(bidsleep["metric"]) == {"heart_rate", "sleep_duration"}
    users = pd.read_parquet(out / "users.parquet")
    assert set(users["user_id"]) == {"nethealth-SYN1", "bidsleep-Bidslab01"}
    assert set(users["dataset"]) == {"nethealth", "bidsleep"}
    manifest = yaml.safe_load(versioning.manifest_path(OUT).read_text())
    assert manifest["input"]["version"] == RAW
    assert manifest["parameters"] == cli.PARAMETERS
    assert manifest["stats"]["bidsleep"]["nights"] == 1
    assert manifest["stats"]["nethealth"]["rows"] == len(nethealth)
    assert manifest["stats"]["nethealth"]["dropped"] == {}
    assert {f["path"] for f in manifest["files"]} == {
        "nethealth.parquet",
        "bidsleep.parquet",
        "users.parquet",
    }
    # A rerun with the same configuration is a no-op, not a rebuild.
    before = versioning.manifest_path(OUT).read_text()
    assert cli.main() == 0
    assert versioning.manifest_path(OUT).read_text() == before


def test_main_refuses_an_unfinished_raw_version(raw_version):
    versioning.manifest_path(RAW).unlink()
    with pytest.raises(versioning.VersionError, match="has no manifest"):
        cli.main()


def test_summary_and_users_table_describe_the_rows():
    frame = pd.DataFrame(
        {
            "user_id": ["u1", "u1", "u2"],
            "provider": ["healthkit", "healthkit", "google_health"],
            "provenance_dataset": ["bidsleep", "bidsleep", "nethealth"],
            "metric": ["heart_rate", "sleep_duration", "steps"],
            "aggregation": ["sample", "interval_total", "daily_total"],
            "started_at": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"], utc=True),
            "ended_at": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-04"], utc=True),
        }
    )
    users = cli.users_table(frame).set_index("user_id")
    assert users.loc["u1", "records"] == 2 and users.loc["u1", "metrics"] == (
        "heart_rate,sleep_duration"
    )
    assert users.loc["u2", "dataset"] == "nethealth"
    summary = cli.summary(frame)
    assert summary["rows"] == 3 and summary["users"] == 2
    assert summary["rows_by_metric"] == {
        "healthkit/heart_rate/sample": 1,
        "healthkit/sleep_duration/interval_total": 1,
        "google_health/steps/daily_total": 1,
    }
    assert summary["first_observation"].startswith("2024-01-01")


def test_validate_drops_each_kind_of_bad_row_once():
    good = {
        "user_id": "u",
        "provider": "healthkit",
        "source_record_id": "r",
        "source_device": "d",
        "metric": "steps",
        "value": 10.0,
        "unit": "count",
        "started_at": pd.Timestamp("2024-01-01T00:00:00Z"),
        "ended_at": pd.Timestamp("2024-01-02T00:00:00Z"),
        "source_timezone": "UTC",
        "aggregation": "daily_total",
        "provenance_dataset": "synthetic",
        "provenance_version": "raw-test",
        "provenance_source": "test",
    }
    rows = [
        good,
        good | {"source_record_id": "p", "provider": "fitbit"},
        good | {"source_record_id": "a", "aggregation": "weekly"},
        good | {"source_record_id": "u2", "unit": "bpm"},
        good | {"source_record_id": "n", "value": -1.0},
        good | {"source_record_id": "e", "ended_at": pd.Timestamp("2023-12-31T00:00:00Z")},
        good | {"source_record_id": "f", "value": 10.5},
        good | {"source_record_id": "z", "metric": "heart_rate", "unit": "bpm", "value": 0.0},
        good,  # same identity as the first row
    ]
    kept, dropped = validate(pd.DataFrame(rows))
    assert len(kept) == 1 and kept.iloc[0]["source_record_id"] == "r"
    assert dropped == {
        "unknown_provider": 1,
        "unknown_aggregation": 1,
        "unit_mismatch": 1,
        "invalid_value": 1,
        "end_before_start": 1,
        "non_integer_steps": 1,
        "zero_heart_rate": 1,
        "duplicate_identity": 1,
    }
