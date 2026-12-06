"""Re-evaluate immutable champion weights on the candidate's validation users.

Historical validation scores cannot be compared with a different data version or split.
This module never fits weights or uses test-user outcomes to decide promotion.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from training import data, evaluate
from training.transformer_model import TransformerModel


def re_evaluate(bundle, prepared):
    bundle, prepared = Path(bundle), Path(prepared)
    manifest = json.loads((bundle / "serving.json").read_text())
    for name in ("meta.json", "transformer.pt"):
        actual = hashlib.sha256((bundle / name).read_bytes()).hexdigest()
        if actual != manifest["sha256"][name]:
            raise ValueError("Champion artifact checksum mismatch")
    info = json.loads((prepared / "prepared.json").read_text())
    if not info["version"].startswith("synthetic-"):
        raise ValueError("Champion evaluation requires a registered synthetic version")
    daily = pd.read_parquet(prepared / "daily.parquet")
    if data.split_hash(daily) != info["split_sha256"]:
        raise ValueError("Prepared split no longer matches its provenance")
    validation = daily[daily["split"] == "val"]
    if validation.empty:
        raise ValueError("Champion evaluation has no validation users")
    model = TransformerModel.load(bundle)
    truth = evaluate.long_truth(validation)
    predictions = model.predict(validation)
    scores = evaluate.score(evaluate.apply_rule(predictions, truth), truth, "val")
    result = {
        "model_version": manifest["model_version"],
        "sha256": manifest["sha256"],
        "source_data_version": manifest["data_version"],
        "common": {
            "data_version": info["version"],
            "manifest_sha256": info["manifest_sha256"],
            "split_sha256": info["split_sha256"],
        },
        "validation": scores,
        "evaluated_at": datetime.now(UTC).isoformat(),
    }
    json.dumps(result, allow_nan=False)
    return result
