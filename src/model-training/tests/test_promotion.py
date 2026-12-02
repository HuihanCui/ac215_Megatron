"""Gate control-flow fixtures are illustrative synthetic metrics, not measured model scores."""

import copy
import json

import pytest

from training import promotion


@pytest.fixture
def run(tmp_path):
    folder = tmp_path / "w14"
    model = folder / "models/transformer"
    model.mkdir(parents=True)
    cfg = {"window": 14}
    (model / "meta.json").write_text(json.dumps({"cfg": cfg}))
    # Byte-integrity fixture only: runtime weight loading is a separate deployment check.
    (model / "transformer.pt").write_bytes(b"synthetic-artifact-bytes")
    score = {"n": 600, "mae": 1.0, "coverage90": 0.9, "width90": 5.0}
    group = {"n": 200, "mae": 1.0}
    policy = promotion.read_json(promotion.POLICY)
    validation = {
        "overall": {"mae_normalised": 0.1},
        "by_metric": {m: copy.deepcopy(score) for m in policy["metrics"]},
        "by_cohort": {
            m: {c: copy.deepcopy(group) for c in policy["cohorts"]} for m in policy["metrics"]
        },
        "by_history": {
            m: {c: copy.deepcopy(group) for c in policy["history_groups"]}
            for m in policy["metrics"]
        },
        "rule": {
            m: {"no_estimate_when_no_reading": 1.0, "estimate_when_reading": 1.0}
            for m in policy["metrics"]
        },
        "attribution": {m: {"n": 150, "accuracy": 0.8} for m in policy["metrics"]},
    }
    metrics = {
        "transformer": {"val": validation},
        "global_correction": {"val": copy.deepcopy(validation)},
    }
    record = {
        "finished_at": "2026-11-26T00:00:00+00:00",
        "models": {"transformer": {"config": cfg}},
        "common": {
            "smoke": False,
            "data_version": "synthetic-fixture-v1",
            "manifest_sha256": "a" * 64,
            "split_sha256": "b" * 64,
            "git_commit": "c" * 40,
        },
    }
    (folder / "metrics.json").write_text(json.dumps(metrics))
    (folder / "run.json").write_text(json.dumps(record))
    return folder


def modify(folder, filename, action):
    path = folder / filename
    value = promotion.read_json(path)
    action(value)
    path.write_text(json.dumps(value))


def assess(run):
    return promotion.assess(run, promotion.read_json(promotion.POLICY))


def test_acceptance_binds_exact_bytes_and_does_not_use_test_scores(run):
    modify(
        run,
        "metrics.json",
        lambda m: m["transformer"].update(scores={"by_metric": {"rhr": {"mae": 1000000}}}),
    )
    out = run.parent / "release"
    assert promotion.main(["--run-root", str(run.parent), "--out", str(out)]) == 0
    report = promotion.read_json(out / "evaluation.json")
    manifest = promotion.read_json(out / "serving.json")
    assert report["accepted"] and report["selected"] == "w14"
    assert manifest["policy_sha256"] == promotion.digest(promotion.POLICY.read_bytes())
    assert manifest["sha256"]["transformer.pt"] == promotion.digest(
        (out / "transformer.pt").read_bytes()
    )
    with pytest.raises(ValueError, match="already exists"):
        promotion.promote(run.parent, out)


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), -1, True])
def test_missing_nonfinite_negative_or_boolean_error_is_rejected(run, bad):
    modify(
        run, "metrics.json", lambda m: m["transformer"]["val"]["by_metric"]["rhr"].update(mae=bad)
    )
    assert not assess(run)["accepted"]
    out = run.parent / "rejected"
    assert promotion.main(["--run-root", str(run.parent), "--out", str(out)]) == 2
    assert not (out / "serving.json").exists()
    assert not (out / "transformer.pt").exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("smoke", True),
        ("git_commit", "unknown"),
        ("manifest_sha256", None),
        ("data_version", "personal-history"),
    ],
)
def test_smoke_and_unverifiable_provenance_cannot_promote(run, field, value):
    modify(run, "run.json", lambda r: r["common"].update({field: value}))
    assert not assess(run)["accepted"]


@pytest.mark.parametrize(
    "field,value",
    [("n", 10), ("mae", 2), ("coverage90", 0.3), ("coverage90", 0.86), ("width90", 0)],
)
def test_accuracy_calibration_and_sample_gates(run, field, value):
    modify(
        run,
        "metrics.json",
        lambda m: m["transformer"]["val"]["by_metric"]["sleep"].update({field: value}),
    )
    assert not assess(run)["accepted"]


def test_group_regression_and_missing_day_rule_are_independent_gates(run):
    modify(
        run,
        "metrics.json",
        lambda m: m["transformer"]["val"]["by_cohort"]["steps"]["paired"].update(mae=2),
    )
    modify(
        run,
        "metrics.json",
        lambda m: m["transformer"]["val"]["rule"]["rhr"].update(no_estimate_when_no_reading=0.5),
    )
    reasons = assess(run)["reasons"]
    assert "steps/paired: baseline regression" in reasons
    assert "rhr: missing-data rule" in reasons


@pytest.mark.parametrize(
    "value,reason",
    [
        ({"n": 150, "accuracy": 0.7}, "sleep: champion attribution regression"),
        ({"n": 140, "accuracy": 0.8}, "sleep: champion attribution sample mismatch"),
    ],
)
def test_champion_attribution_may_not_drop(run, value, reason):
    """Policy v2: the candidate must attribute error to the right device at least as often as
    the incumbent on the same paired validation days; an attribution measured on other days or
    users is not a comparison."""
    current = assess(run)
    previous = {
        "common": copy.deepcopy(current["common"]),
        "validation": copy.deepcopy(current["validation"]),
    }
    assert promotion.assess(run, promotion.read_json(promotion.POLICY), previous)["accepted"]
    previous["validation"]["attribution"]["sleep"] = {"n": 150, "accuracy": 0.9}
    modify(
        run,
        "metrics.json",
        lambda m: m["transformer"]["val"]["attribution"].update(sleep=value),
    )
    result = promotion.assess(run, promotion.read_json(promotion.POLICY), previous)
    assert not result["accepted"] and reason in result["reasons"]


@pytest.mark.parametrize(
    "value,reason",
    [
        ({}, "steps: insufficient paired attribution samples"),
        ({"n": 20, "accuracy": 0.9}, "steps: insufficient paired attribution samples"),
        ({"n": 150, "accuracy": 1.2}, "steps: invalid attribution"),
        ({"n": 150}, "invalid or missing evidence (ValueError)"),
    ],
)
def test_attribution_evidence_is_required_without_a_champion(run, value, reason):
    modify(
        run,
        "metrics.json",
        lambda m: m["transformer"]["val"]["attribution"].update(steps=value),
    )
    result = assess(run)
    assert not result["accepted"] and reason in result["reasons"]


def test_champion_requires_same_validation_data_and_nonregression(run):
    current = assess(run)
    previous = {
        "common": copy.deepcopy(current["common"]),
        "validation": copy.deepcopy(current["validation"]),
    }
    previous["validation"]["by_metric"]["rhr"]["mae"] = 0.5
    previous["common"]["split_sha256"] = "d" * 64
    result = promotion.assess(run, promotion.read_json(promotion.POLICY), previous)
    assert not result["accepted"]
    assert "rhr: champion regression" in result["reasons"]
    assert "champion evaluated on different split_sha256" in result["reasons"]


def test_incomplete_or_changed_artifact_fails_closed(run, monkeypatch):
    original = promotion.assess

    def changing(*args, **kwargs):
        report = original(*args, **kwargs)
        (run / "models/transformer/transformer.pt").write_bytes(b"changed")
        return report

    monkeypatch.setattr(promotion, "assess", changing)
    out = run.parent / "release"
    with pytest.raises(ValueError, match="changed"):
        promotion.promote(run.parent, out)
    assert not out.exists()


def test_empty_run_root_has_no_release_artifacts(tmp_path):
    report = promotion.promote(tmp_path, tmp_path / "release")
    assert not report["accepted"] and report["candidates"] == []
    assert sorted(p.name for p in (tmp_path / "release").iterdir()) == ["evaluation.json"]


def test_missing_evidence_and_hidden_nonfinite_values_are_rejected(run):
    modify(
        run,
        "metrics.json",
        lambda m: m["transformer"]["val"]["by_cohort"]["rhr"]["paired"].update(
            width90=float("nan")
        ),
    )
    assert not assess(run)["accepted"]
    (run / "metrics.json").unlink()
    assert not assess(run)["accepted"]


def test_mixed_validation_splits_cannot_be_ranked_together(run):
    import shutil

    other = run.parent / "w30"
    shutil.copytree(run, other)
    modify(other, "run.json", lambda r: r["common"].update(split_sha256="d" * 64))
    result = promotion.promote(run.parent, run.parent / "release")
    assert not result["accepted"]
    assert all(not r["accepted"] for r in result["candidates"])
    assert not (run.parent / "release/serving.json").exists()
