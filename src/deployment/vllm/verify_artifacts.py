"""Verify the evaluated Step 32 PEFT adapter and its complete pinned HF base."""

import argparse
import hashlib
import json
from pathlib import Path

BASE_MANIFEST_SHA = "6802f6887d0f75414e4b77c433499ed098a21b9bf747d6a2583510a717c949da"
ADAPTER_HASHES = {
    "adapter_model.safetensors": "d6dcac6796efaf80212083bcb052fdc60d5b0b6a26137b32e9fa2816afd9c2c2",
    "adapter_config.json": "94790a597698e51a388413d0b1e15251009ac12c50fcfd2881b067ba0d58b506",
}


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def verify(base, adapter):
    manifest = base / "healthops-snapshot.json"
    if digest(manifest) != BASE_MANIFEST_SHA:
        raise ValueError("Base manifest does not match the evaluated snapshot")
    files = json.loads(manifest.read_text())["files"]
    for folder, expected in [(base, files), (adapter, ADAPTER_HASHES)]:
        for name, sha in expected.items():
            if Path(name).name != name or digest(folder / name) != sha:
                raise ValueError(f"Artifact checksum mismatch: {name}")
    return {
        "base_files": len(files),
        "adapter_files": len(ADAPTER_HASHES),
        "verified": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--adapter", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.base, args.adapter)))
