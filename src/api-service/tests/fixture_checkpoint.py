"""A small, checksum-pinned Transformer checkpoint for tests of the serving path.

The production weights are pulled from the bucket at image build time and never enter Git, so
tests build a tiny network with the same architecture and pin it the same way
(`serving.json` with SHA-256 of `transformer.pt` and `meta.json`). Accuracy is not claimed.
"""

import hashlib
import json
from pathlib import Path

FIXTURE_CFG = dict(d_model=8, heads=2, layers=1, ff=16, dropout=0.0, window=14)


def write_checkpoint(folder: Path, cfg: dict | None = None, seed: int = 42) -> dict:
    """Write transformer.pt, meta.json and serving.json; return the serving manifest."""
    import torch

    from healthops.reconciliation.model import build_net

    cfg = cfg or FIXTURE_CFG
    folder.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(seed)
    torch.save(build_net(cfg).state_dict(), folder / "transformer.pt")
    scaler = {k: {"mean": 100.0, "sd": 1.0} for k in ("sleep", "steps", "rhr")}
    scaler["steps"]["mean"] = 8.0
    (folder / "meta.json").write_text(json.dumps({"cfg": cfg, "scaler": scaler}))
    manifest = {
        "model_version": "fixture",
        "data_version": "synthetic-fixture",
        "sha256": {
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in ("meta.json", "transformer.pt")
        },
    }
    (folder / "serving.json").write_text(json.dumps(manifest))
    return manifest
