"""BIDSleep mapping on synthetic files shaped like the published nights (no real nights here)."""

import numpy as np
import pandas as pd
from scipy.io import savemat

from processor import bidsleep


def night(raw_dir, subject, number, hr_rows, labels=None, rec_start="2024-03-10 01:30:00"):
    """Write hr.csv (and labels.mat unless labels is None) and list both in SHA256SUMS.txt."""
    folder = raw_dir / subject / str(number)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "hr.csv").write_text("\n".join(hr_rows) + "\n")
    lines = [f"{'0' * 64}  {subject}/{number}/hr.csv"]
    if labels is not None:
        savemat(
            folder / "labels.mat",
            {"recStart": np.array([rec_start]), "expert_label": np.array(labels)},
        )
        lines.append(f"{'0' * 64}  {subject}/{number}/labels.mat")
    with (raw_dir / "SHA256SUMS.txt").open("a") as stream:
        stream.write("\n".join(lines) + "\n")


def test_nights_lists_only_downloaded_pairs_in_numeric_order(tmp_path):
    (tmp_path / "SHA256SUMS.txt").write_text(f"{'0' * 64}  README.md\n")
    night(tmp_path, "Bidslab02", 10, ["1710034200,60"])
    night(tmp_path, "Bidslab02", 2, ["1710034200,60"])
    night(tmp_path, "Bidslab01", 1, ["1710034200,60"])
    # Listed in the checksum file but never downloaded: no folder, so not a night.
    with (tmp_path / "SHA256SUMS.txt").open("a") as stream:
        stream.write(f"{'0' * 64}  Bidslab09/1/hr.csv\n")
    assert bidsleep.nights(tmp_path) == [
        ("Bidslab01", "1"),
        ("Bidslab02", "2"),
        ("Bidslab02", "10"),
    ]


def test_heart_rate_rows_keep_valid_samples_with_stable_identities(tmp_path):
    (tmp_path / "SHA256SUMS.txt").write_text("")
    night(
        tmp_path,
        "Bidslab01",
        1,
        ["1710034200,61.5", "1710034205,0", "not-a-time,70", "1710034210,inf", "1710034215,64"],
    )
    rows = bidsleep.heart_rate_rows(tmp_path, "Bidslab01", "1", "raw-test")
    # Zero, non-finite and unparseable rows are dropped; the rest are UTC samples.
    assert list(rows["value"]) == [61.5, 64.0]
    assert list(rows["source_record_id"]) == [
        "bidsleep:hr:Bidslab01/1:1710034200",
        "bidsleep:hr:Bidslab01/1:1710034215",
    ]
    assert (rows["started_at"] == rows["ended_at"]).all()
    assert rows["started_at"].iloc[0] == pd.Timestamp("2024-03-10T01:30:00Z")
    assert set(rows["aggregation"]) == {"sample"} and set(rows["provider"]) == {"healthkit"}
    assert set(rows["user_id"]) == {"bidsleep-Bidslab01"}


def test_sleep_row_counts_sleep_epochs_and_spans_the_labelled_recording(tmp_path):
    (tmp_path / "SHA256SUMS.txt").write_text("")
    # 0 wake, 1-4 sleep stages, 5 unknown: four sleep epochs of 30 s out of six.
    night(tmp_path, "Bidslab01", 1, ["1710034200,60"], labels=[0, 1, 2, 3, 4, 5])
    row = bidsleep.sleep_row(tmp_path, "Bidslab01", "1", "raw-test")
    assert row["value"] == 4 * bidsleep.EPOCH_SECONDS
    # recStart is US Eastern local time (EST on 2024-03-10 01:30), stored as UTC.
    assert row["started_at"] == pd.Timestamp("2024-03-10T06:30:00Z")
    assert row["ended_at"] == row["started_at"] + pd.Timedelta(seconds=6 * 30)
    assert row["source_record_id"] == "bidsleep:sleep:Bidslab01/1"
    assert row["aggregation"] == "interval_total" and row["unit"] == "s"


def test_sleep_row_is_none_without_usable_labels(tmp_path):
    (tmp_path / "SHA256SUMS.txt").write_text("")
    night(tmp_path, "Bidslab01", 1, ["1710034200,60"])  # no labels.mat at all
    assert bidsleep.sleep_row(tmp_path, "Bidslab01", "1", "raw-test") is None
    night(tmp_path, "Bidslab01", 2, ["1710034200,60"], labels=[5, 5, 5])  # only unknown
    assert bidsleep.sleep_row(tmp_path, "Bidslab01", "2", "raw-test") is None
    savemat(tmp_path / "Bidslab01" / "2" / "labels.mat", {"dreem_label": np.array([1, 2])})
    assert bidsleep.sleep_row(tmp_path, "Bidslab01", "2", "raw-test") is None


def test_load_combines_nights_and_reports_missing_labels(tmp_path):
    (tmp_path / "SHA256SUMS.txt").write_text("")
    night(tmp_path, "Bidslab01", 1, ["1710034200,60", "1710034205,62"], labels=[1, 1, 0])
    night(tmp_path, "Bidslab01", 2, ["1710120600,58"])
    night(tmp_path, "Bidslab02", 1, ["1710034200,70"], labels=[2, 3])
    rows, stats = bidsleep.load(tmp_path, "raw-test")
    assert stats == {"nights": 3, "subjects": 2, "nights_without_usable_labels": 1}
    assert (rows["metric"] == "heart_rate").sum() == 4
    assert (rows["metric"] == "sleep_duration").sum() == 2
    assert set(rows["provenance_version"]) == {"raw-test"}
