"""Fail-closed validation gate and immutable reconciliation serving bundle.

Only validation users decide promotion. Test scores remain reporting-only. This command
creates a candidate release directory; it does not contact a cloud or change a running API.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path

POLICY = Path(__file__).with_name("promotion-policy-v1.json")
ARTIFACTS = ("meta.json", "transformer.pt")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text())


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Missing or non-finite numeric metric")
    return value


def assess(folder, policy, champion=None):
    """Read one completed training run; malformed or incomplete evidence is a rejection."""
    folder = Path(folder)
    report = {"run": folder.name, "accepted": False, "reasons": []}
    reasons = report["reasons"]

    def require(condition, reason):
        if not condition:
            reasons.append(reason)

    try:
        metrics, record = read_json(folder / "metrics.json"), read_json(folder / "run.json")
        common = {
            key: record["common"][key]
            for key in ("data_version", "manifest_sha256", "split_sha256", "git_commit", "smoke")
        }
        json.dumps(common, allow_nan=False)
        require(common["smoke"] is False, "smoke run cannot be promoted")
        require(
            bool(re.fullmatch(r"synthetic-[A-Za-z0-9._-]+", common["data_version"])),
            "synthetic data version required",
        )
        for field, size in (("manifest_sha256", 64), ("split_sha256", 64), ("git_commit", 40)):
            require(
                bool(re.fullmatch(r"[0-9a-f]{" + str(size) + "}", common[field])),
                f"invalid {field}",
            )
        require(
            datetime.fromisoformat(record["finished_at"]).tzinfo is not None,
            "training completion timestamp must include a timezone",
        )
        candidate = metrics["transformer"]["val"]
        # Reject hidden NaN/Infinity in any validation subgroup, even fields not thresholded.
        json.dumps(candidate, allow_nan=False)
        baseline = metrics["global_correction"]["val"]
        if champion is not None:
            for field in ("data_version", "manifest_sha256", "split_sha256"):
                require(
                    champion["common"][field] == common[field],
                    f"champion evaluated on different {field}",
                )
        for metric, bounds in policy["metrics"].items():
            score = candidate["by_metric"][metric]
            base = baseline["by_metric"][metric]
            n, mae = number(score["n"]), number(score["mae"])
            require(
                type(score["n"]) is int and n >= policy["minimum_samples"],
                f"{metric}: insufficient validation samples",
            )
            require(0 <= mae <= bounds["maximum_mae"], f"{metric}: absolute MAE threshold")
            require(number(base["n"]) == n, f"{metric}: baseline sample mismatch")
            require(
                0 <= number(base["mae"])
                and mae <= base["mae"] * policy["maximum_baseline_mae_ratio"],
                f"{metric}: baseline regression",
            )
            coverage, width = number(score["coverage90"]), number(score["width90"])
            require(
                policy["minimum_coverage90"] <= coverage <= policy["maximum_coverage90"],
                f"{metric}: interval calibration",
            )
            require(0 < width <= bounds["maximum_width90"], f"{metric}: interval width")
            rules = candidate["rule"][metric]
            require(
                number(rules["no_estimate_when_no_reading"]) == 1, f"{metric}: missing-data rule"
            )
            require(
                number(rules["estimate_when_reading"]) == 1, f"{metric}: incomplete predictions"
            )
            for kind, groups in (
                ("by_cohort", policy["cohorts"]),
                ("by_history", policy["history_groups"]),
            ):
                for group in groups:
                    c, b = candidate[kind][metric][group], baseline[kind][metric][group]
                    require(
                        type(c["n"]) is int
                        and c["n"] >= policy["minimum_group_samples"]
                        and c["n"] == number(b["n"]),
                        f"{metric}/{group}: insufficient or mismatched samples",
                    )
                    error, reference = number(c["mae"]), number(b["mae"])
                    require(
                        0 <= error
                        and 0 <= reference
                        and error <= reference * policy["maximum_group_baseline_mae_ratio"],
                        f"{metric}/{group}: baseline regression",
                    )
            # Paired attribution: does the estimate move away from the device that is really
            # worse? Validation paired days only; a missing value rejects like every other metric.
            paired = candidate["attribution"].get(metric, {})
            require(
                type(paired.get("n")) is int and paired["n"] >= policy["minimum_samples"],
                f"{metric}: insufficient paired attribution samples",
            )
            accuracy = number(paired.get("accuracy"))
            require(0 <= accuracy <= 1, f"{metric}: invalid attribution")
            if champion is not None:
                previous = champion["validation"]["by_metric"][metric]
                require(number(previous["n"]) == n, f"{metric}: champion sample mismatch")
                require(
                    0 <= number(previous["mae"])
                    and mae <= previous["mae"] * policy["maximum_champion_mae_ratio"],
                    f"{metric}: champion regression",
                )
                incumbent = champion["validation"]["attribution"].get(metric, {})
                require(
                    number(incumbent.get("n")) == paired["n"],
                    f"{metric}: champion attribution sample mismatch",
                )
                require(
                    accuracy
                    >= number(incumbent.get("accuracy"))
                    - policy["maximum_champion_attribution_drop"],
                    f"{metric}: champion attribution regression",
                )
        ranking = number(candidate["overall"]["mae_normalised"])
        require(ranking >= 0, "invalid normalized validation MAE")
        artifact = folder / "models/transformer"
        hashes = {}
        for name in ARTIFACTS:
            path = artifact / name
            require(
                not path.is_symlink() and path.is_file() and path.stat().st_size > 0,
                f"invalid artifact {name}",
            )
            hashes[name] = digest(path.read_bytes())
        meta = read_json(artifact / "meta.json")
        require(
            meta["cfg"] == record["models"]["transformer"]["config"],
            "artifact configuration mismatch",
        )
        report.update(
            common=common,
            validation=candidate,
            validation_mae=ranking,
            sha256=hashes,
            metrics_sha256=digest((folder / "metrics.json").read_bytes()),
            run_sha256=digest((folder / "run.json").read_bytes()),
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        reasons.append(f"invalid or missing evidence ({type(exc).__name__})")
    report["accepted"] = not reasons
    return report


def promote(run_root, output, *, champion=None, champion_bundle=None, prepared=None):
    """Evaluate all windows; write approved bytes to a new output directory only.

    Existing outputs are never overwritten. The deployment stage must independently verify
    serving.json checksums and load the model before changing a running service.
    """
    policy = read_json(POLICY)
    root, output = Path(run_root), Path(output)
    if output.exists():
        raise ValueError("Promotion output already exists; use a new release directory")
    folders = sorted(p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"w[0-9]+", p.name))
    if champion and champion_bundle:
        raise ValueError("Choose a champion bundle or an existing evaluation, not both")
    if champion_bundle:
        if not prepared:
            raise ValueError("Champion re-evaluation requires the candidate prepared table")
        from training.champion import re_evaluate

        previous = re_evaluate(champion_bundle, prepared)
    else:
        previous = read_json(champion) if champion else None
    reports = [assess(path, policy, previous) for path in folders]
    accepted = [report for report in reports if report["accepted"]]
    # Cross-window ranking is meaningful only on exactly the same version/split/code.
    identities = {
        tuple(
            r["common"][k]
            for k in ("data_version", "manifest_sha256", "split_sha256", "git_commit")
        )
        for r in accepted
    }
    if len(identities) > 1:
        for report in accepted:
            report["accepted"] = False
            report["reasons"].append("candidate windows have inconsistent provenance")
        accepted = []
    winner = min(accepted, key=lambda r: (r["validation_mae"], r["run"])) if accepted else None
    evaluation = {
        "version": 1,
        "policy": policy["version"],
        "policy_sha256": digest(POLICY.read_bytes()),
        "accepted": winner is not None,
        "selected": winner["run"] if winner else None,
        "candidates": reports,
        "champion": previous,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    payloads = {}
    if winner:
        for name in ARTIFACTS:
            data = (root / winner["run"] / "models/transformer" / name).read_bytes()
            if digest(data) != winner["sha256"][name]:
                raise ValueError("Artifact changed during promotion")
            payloads[name] = data
        serving = {
            "model_version": f"{policy['version']}-{winner['sha256']['transformer.pt'][:16]}",
            "data_version": winner["common"]["data_version"],
            "sha256": winner["sha256"],
            "common": winner["common"],
            "validation": winner["validation"],
            "policy_sha256": evaluation["policy_sha256"],
        }
        payloads["serving.json"] = (json.dumps(serving, indent=2, allow_nan=False) + "\n").encode()
    serialized = json.dumps(evaluation, indent=2, allow_nan=False) + "\n"
    # Write the completion report last. Object-backed mounts do not guarantee directory
    # rename atomicity; consumers must require evaluation.json plus matching artifact hashes.
    output.mkdir(exist_ok=False)
    for name, data in payloads.items():
        (output / name).write_bytes(data)
    (output / "evaluation.json").write_text(serialized)
    return evaluation


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", required=True)
    parser.add_argument("--out", required=True)
    champion = parser.add_mutually_exclusive_group()
    champion.add_argument(
        "--champion", help="Serving manifest re-evaluated on the candidate validation split"
    )
    champion.add_argument(
        "--champion-bundle", help="Immutable current serving bundle to re-evaluate"
    )
    parser.add_argument("--prepared", help="Candidate prepared table for champion re-evaluation")
    args = parser.parse_args(argv)
    report = promote(
        args.run_root,
        args.out,
        champion=args.champion,
        champion_bundle=args.champion_bundle,
        prepared=args.prepared,
    )
    print(
        json.dumps(
            {
                "accepted": report["accepted"],
                "selected": report["selected"],
                "policy": report["policy"],
            }
        )
    )
    return 0 if report["accepted"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
