"""Check the accepted local synthetic reconciliation bundle before starting the demo."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/ml-workflow"))
from pipeline.artifacts import read_bundle  # noqa: E402

CHECKPOINT_SHA = "aa0ade6eaac5c5c8f03a235268442afa66f38e90a630782517727e6c655c5fef"
TRAINING_COMMIT = "4f77d1f9f63b532122b4ebeb702f38f9cbb266f8"


def verify(folder):
    serving, _ = read_bundle(
        folder,
        ROOT / "src/model-training/training/promotion-policy-v1.json",
        expected_commit=TRAINING_COMMIT,
        expected_data_version="synthetic-v0.2",
    )
    if serving["sha256"]["transformer.pt"] != CHECKPOINT_SHA:
        raise ValueError("The demo requires the pinned accepted reconciliation checkpoint")
    return serving["model_version"]


def main():
    folder = Path(os.getenv("WEB_DEMO_RECONCILE_DIR", str(ROOT / ".local/models/reconciliation")))
    try:
        version = verify(folder)
    except (OSError, ValueError, KeyError, TypeError):
        print(
            "Reconciliation bundle missing or invalid. Set WEB_DEMO_RECONCILE_DIR to the "
            "verified accepted bundle containing transformer.pt, meta.json, serving.json and "
            "evaluation.json. See src/web-frontend/README.md. No training or download was started."
        )
        return 1
    print(f"Reconciliation ready: {version} (CPU, synthetic-trained).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
