"""Verify a completed synthetic model candidate before copying it into an API build context.

This checks a trusted producer's gate/provenance/byte contract. Runtime architecture loading
and rollout remain separate required checks; hashes alone are not a signature of model quality.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

FILES = ("transformer.pt", "meta.json", "serving.json", "evaluation.json")


def sha256(value):
    return hashlib.sha256(value).hexdigest()


def read_bundle(folder, policy_path, *, expected_commit, expected_data_version):
    if not re.fullmatch(r"[a-f0-9]{40}", expected_commit):
        raise ValueError("Expected the tested full commit SHA")
    folder = Path(folder)
    payloads = {}
    for name in FILES:
        path = folder / name
        limit = 512 * 1024 * 1024 if name == "transformer.pt" else 1024 * 1024
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError(f"Missing, linked or oversized candidate artifact: {name}")
        payloads[name] = path.read_bytes()
    serving = json.loads(payloads["serving.json"])
    evaluation = json.loads(payloads["evaluation.json"])
    json.dumps(serving, allow_nan=False)
    json.dumps(evaluation, allow_nan=False)
    if evaluation.get("accepted") is not True or evaluation.get("version") != 1:
        raise ValueError("Candidate has no accepted completion report")
    selected = [item for item in evaluation["candidates"] if item["run"] == evaluation["selected"]]
    if len(selected) != 1 or selected[0].get("accepted") is not True:
        raise ValueError("Candidate selection is ambiguous or rejected")
    candidate = selected[0]
    policy_bytes = Path(policy_path).read_bytes()
    expected_policy = sha256(policy_bytes)
    if (
        evaluation["policy_sha256"] != expected_policy
        or serving["policy_sha256"] != expected_policy
        or evaluation["policy"] != json.loads(policy_bytes)["version"]
    ):
        raise ValueError("Candidate uses a different promotion policy")
    if (
        candidate["common"] != serving["common"]
        or candidate["validation"] != serving["validation"]
        or serving["common"]["git_commit"] != expected_commit
        or serving["data_version"] != expected_data_version
        or serving["common"]["data_version"] != expected_data_version
        or serving["common"]["smoke"] is not False
    ):
        raise ValueError("Candidate provenance or validation binding does not match")
    if candidate["sha256"] != serving["sha256"] or set(serving["sha256"]) != {
        "transformer.pt",
        "meta.json",
    }:
        raise ValueError("Candidate artifact manifest does not match its gate")
    for name, expected in serving["sha256"].items():
        if sha256(payloads[name]) != expected:
            raise ValueError(f"Candidate artifact checksum mismatch: {name}")
    return serving, payloads


def stage_bundle(folder, output, policy_path, *, expected_commit, expected_data_version):
    output = Path(output).resolve()
    build_context = (
        output.name == "reconcile"
        and output.parent.name == "models"
        and output.parent.parent.name == "api-service"
    )
    if ".local" not in output.parts and not build_context:
        raise ValueError(
            "Model bytes must stay in ignored local state or the dedicated API build context"
        )
    serving, payloads = read_bundle(
        folder,
        policy_path,
        expected_commit=expected_commit,
        expected_data_version=expected_data_version,
    )
    output.mkdir(parents=True, exist_ok=False)
    for name, data in payloads.items():
        (output / name).write_bytes(data)
    return {
        "model_version": serving["model_version"],
        "data_version": serving["data_version"],
        "sha256": serving["sha256"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "output", "policy", "expected-commit", "expected-data-version"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args(argv)
    result = stage_bundle(
        args.input,
        args.output,
        args.policy,
        expected_commit=args.expected_commit,
        expected_data_version=args.expected_data_version,
    )
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
