"""Decide whether a reconciliation retraining starts, and on which registered dataset.

Two ways in. A successful main-branch change: the input is a repository diff summary, not
data rows, and the newest registered synthetic version wins. A manual start (`workflow_dispatch`):
the summary carries `manual: true` and an optional `requested_version`, which must be registered.
Dataset registration means committing a synthetic DVC pointer and its matching manifest.
"""

import argparse
import json
import re
from pathlib import Path

import yaml

CODE_PREFIXES = (
    "src/model-training/training/",
    "src/ml-workflow/",
    "src/api-service/healthops/reconciliation/",
)
BUILD_FILES = {
    "src/model-training/Dockerfile",
    "src/model-training/pyproject.toml",
    "src/model-training/uv.lock",
    "src/ml-workflow/Dockerfile",
    "src/ml-workflow/pyproject.toml",
    "src/ml-workflow/uv.lock",
}


def relevant(path):
    return (
        (path.startswith(CODE_PREFIXES) and Path(path).suffix in {".py", ".json"})
        or path in BUILD_FILES
        or bool(
            re.fullmatch(
                r"data/(synthetic/synthetic-v[0-9.]+\.dvc|manifests/synthetic-v[0-9.]+\.yaml)", path
            )
        )
    )


def registered_datasets(root):
    """Registered synthetic versions, oldest first by numeric version."""
    versions = []
    for pointer in (Path(root) / "data/synthetic").glob("synthetic-v*.dvc"):
        match = re.fullmatch(r"synthetic-v([0-9]+(?:\.[0-9]+)*)", pointer.stem)
        if not match:
            continue
        manifest = Path(root) / "data/manifests" / (pointer.stem + ".yaml")
        if (
            not manifest.is_file()
            or yaml.safe_load(manifest.read_text()).get("version") != pointer.stem
        ):
            raise ValueError(
                "Synthetic dataset registration requires a matching versioned manifest"
            )
        versions.append((tuple(int(n) for n in match[1].split(".")), pointer.stem))
    if not versions:
        raise ValueError("No registered synthetic dataset")
    return [name for _, name in sorted(versions)]


def newest_dataset(root):
    return registered_datasets(root)[-1]


def requested_dataset(root, requested):
    """A manual start names a registered version or takes the newest one."""
    registered = registered_datasets(root)
    if not requested:
        return registered[-1]
    if requested not in registered:
        raise ValueError(f"{requested} is not a registered synthetic dataset")
    return requested


def decide(summary, root):
    if summary.get("manual"):
        return {
            "retrain": True,
            "data_version": requested_dataset(root, summary.get("requested_version")),
            "reason": "started by hand",
        }
    if summary.get("stale"):
        return {"retrain": False, "reason": "superseded main commit"}
    changed = (
        summary.get("initial")
        or summary.get("incomplete_diff")
        or any(relevant(p) for p in summary["files"])
    )
    if not changed:
        return {"retrain": False, "reason": "no reconciliation code or synthetic dataset change"}
    return {
        "retrain": True,
        "data_version": newest_dataset(root),
        "reason": "registered data or code change",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--changes", type=Path, required=True)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args(argv)
    result = decide(json.loads(args.changes.read_text()), args.repository)
    if args.github_output:
        with args.github_output.open("a") as output:
            output.write(f"retrain={str(result['retrain']).lower()}\n")
            output.write(f"data_version={result.get('data_version', '')}\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
