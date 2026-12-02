"""healthops-holdout: score saved model bundles on one split of a prepared table.

    healthops-holdout --prepared <dir with daily.parquet + prepared.json> --split test \\
        --bundle champion=<bundle dir> --bundle candidate=<bundle dir> --out <new dir>

The second held-out comparison of the retraining plan: the frozen test users of an earlier
version (the split is a deterministic hash of the user id, so re-preparing that version gives
the same users) scored with the champion and the candidate. Each bundle needs serving.json,
meta.json and transformer.pt; the two file hashes are verified against serving.json before the
weights are loaded. Nothing is fitted and nothing is decided here: the output is
evaluation.json (the same structure as the gate's validation scores, per bundle) and
RESULTS.md with the per-metric and per-cohort tables and the differences to the first bundle.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from training import data, evaluate
from training.evaluate import UNITS
from training.transformer_model import TransformerModel

SPLITS = ("train", "val", "test")


def load_bundle(folder: Path) -> tuple[TransformerModel, dict]:
    """The model and its serving manifest, after the checksums match."""
    folder = Path(folder)
    manifest = json.loads((folder / "serving.json").read_text())
    for name in ("meta.json", "transformer.pt"):
        actual = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        if actual != manifest["sha256"][name]:
            raise ValueError(f"{folder}: checksum of {name} does not match serving.json")
    return TransformerModel.load(folder), manifest


def score_bundles(prepared: Path, split: str, bundles: dict[str, Path]) -> dict:
    prepared = Path(prepared)
    info = json.loads((prepared / "prepared.json").read_text())
    daily = pd.read_parquet(prepared / "daily.parquet")
    if data.split_hash(daily) != info["split_sha256"]:
        raise ValueError("Prepared split no longer matches its provenance")
    part = daily[daily["split"] == split]
    if part.empty:
        raise ValueError(f"no users in split {split!r}")
    truth = evaluate.long_truth(part)
    results = {}
    for name, folder in bundles.items():
        model, manifest = load_bundle(folder)
        predictions = evaluate.apply_rule(model.predict(part), truth)
        results[name] = {
            "bundle": str(folder),
            "model_version": manifest.get("model_version"),
            "source_data_version": manifest.get("data_version"),
            "sha256": manifest["sha256"],
            "scores": evaluate.score(predictions, truth, split),
        }
    return {
        "version": 1,
        "evaluated_at": datetime.now(UTC).isoformat(),
        "prepared": {
            "data_version": info["version"],
            "manifest_sha256": info.get("manifest_sha256"),
            "split_sha256": info["split_sha256"],
            "split": split,
            "users": int(part["user_id"].nunique()),
            "user_days": int(len(part)),
        },
        "bundles": results,
    }


def _row(label: str, scores: dict, reference: dict | None, attribution: tuple = ()) -> str:
    """One table row; `attribution` is (own, reference) paired-attribution dicts when shown."""
    cells = [label]
    for key in ("mae", "coverage90", "width90"):
        value = scores.get(key)
        text = "" if value is None else f"{value:.2f}" if key != "coverage90" else f"{value:.3f}"
        if reference and value is not None and reference.get(key) is not None:
            delta = value - reference[key]
            text += f" ({delta:+.2f})" if key != "coverage90" else f" ({delta:+.3f})"
        cells.append(text)
    if attribution:
        own, ref = attribution
        text = "" if own.get("accuracy") is None else f"{own['accuracy']:.3f}"
        if text and ref and ref.get("accuracy") is not None:
            text += f" ({own['accuracy'] - ref['accuracy']:+.3f})"
        cells.append(text)
    cells.append(str(scores.get("n", "")))
    return "| " + " | ".join(cells) + " |"


def render_markdown(report: dict) -> str:
    p = report["prepared"]
    names = list(report["bundles"])
    first = names[0] if names else None
    lines = [
        f"# Held-out comparison on {p['data_version']}, split {p['split']}",
        "",
        f"{p['users']} users, {p['user_days']} user-days; split {p['split_sha256'][:12]}, "
        f"manifest {str(p['manifest_sha256'])[:12]}. Differences in parentheses are against "
        f"`{first}`.",
        "",
    ]
    for name, item in report["bundles"].items():
        lines += [
            f"## {name}: {item['model_version']} (trained on {item['source_data_version']})",
            "",
            "| Metric | MAE | Coverage 90 % | Width 90 % | Attribution (paired days) | n |",
            "|---|---|---|---|---|---|",
        ]
        ref = report["bundles"][first]["scores"] if name != first else None
        for metric in data.METRICS:
            scores = item["scores"]["by_metric"][metric]
            lines.append(
                _row(
                    f"{metric} ({UNITS[metric]})",
                    scores,
                    ref["by_metric"][metric] if ref else None,
                    (
                        item["scores"]["attribution"].get(metric, {}),
                        ref["attribution"].get(metric, {}) if ref else None,
                    ),
                )
            )
        lines += [
            "",
            "| Cohort, metric | MAE | Coverage 90 % | Width 90 % | n |",
            "|---|---|---|---|---|",
        ]
        for metric in data.METRICS:
            for cohort, scores in sorted(item["scores"]["by_cohort"][metric].items()):
                lines.append(
                    _row(
                        f"{cohort}, {metric}",
                        scores,
                        ref["by_cohort"][metric].get(cohort) if ref else None,
                    )
                )
        overall = item["scores"]["overall"]
        lines += [
            "",
            f"Normalised MAE {overall['mae_normalised']:.4f}; mean coverage "
            f"{overall['coverage90']:.3f}.",
            "",
        ]
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--prepared", required=True)
    p.add_argument("--split", default="test", choices=SPLITS)
    p.add_argument(
        "--bundle", action="append", required=True, metavar="NAME=DIR", help="repeatable"
    )
    p.add_argument("--out", required=True, help="new directory for evaluation.json and RESULTS.md")
    args = p.parse_args(argv)
    bundles = {}
    for item in args.bundle:
        name, _, folder = item.partition("=")
        if not name or not folder:
            p.error(f"--bundle expects NAME=DIR, got {item!r}")
        bundles[name] = Path(folder)
    out = Path(args.out)
    if out.exists():
        raise SystemExit(f"{out} already exists; choose a new output directory")
    report = score_bundles(Path(args.prepared), args.split, bundles)
    out.mkdir(parents=True)
    (out / "evaluation.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    text = render_markdown(report)
    (out / "RESULTS.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
