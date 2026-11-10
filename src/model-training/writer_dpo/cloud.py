"""Stage immutable GCS inputs, run NeMo, and persist results from a Vertex worker."""

import argparse
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

from writer_dpo.data import file_hash, write_json


def gcs_path(uri):
    parsed = urlparse(uri)
    key = parsed.path.lstrip("/")
    if parsed.scheme != "gs" or not parsed.netloc or not key or parsed.query or parsed.fragment:
        raise ValueError("Expected a bucket and object prefix in a gs:// URI")
    if ".." in PurePosixPath(key).parts:
        raise ValueError("Parent paths are not allowed")
    return parsed.netloc, key.rstrip("/")


def safe_file(root, name):
    if not name or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts:
        raise ValueError("Unsafe manifest path")
    target = root / name
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("Manifest path escapes its destination")
    return target


def fetch_manifest(client, uri, expected_hash, destination, manifest_name):
    """Only files listed by a hash-pinned manifest may be downloaded."""
    bucket, prefix = gcs_path(uri)
    destination.mkdir(parents=True, exist_ok=False)
    manifest_path = destination / manifest_name
    client.bucket(bucket).blob(f"{prefix}/{manifest_name}").download_to_filename(manifest_path)
    if file_hash(manifest_path) != expected_hash:
        raise ValueError("Remote manifest differs from the approved manifest hash")
    manifest = json.loads(manifest_path.read_text())
    if not manifest.get("files"):
        raise ValueError("Empty input manifest")
    for name, digest in manifest["files"].items():
        path = safe_file(destination, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        client.bucket(bucket).blob(f"{prefix}/{name}").download_to_filename(path)
        if file_hash(path) != digest:
            raise ValueError(f"Remote artifact checksum mismatch: {name}")
    return manifest


def upload_results(client, output, uri, previous):
    """Periodic uploads are provisional; only a final receipt marks a complete run."""
    bucket, prefix = gcs_path(uri)
    for path in sorted(output.rglob("*")):
        if path.is_symlink():
            raise ValueError("Output symlinks are not publishable artifacts")
        if not path.is_file():
            continue
        relative = path.relative_to(output).as_posix()
        if relative == "receipt.json":
            continue
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
        if previous.get(relative) == signature:
            continue
        client.bucket(bucket).blob(f"{prefix}/{relative}").upload_from_filename(path)
        previous[relative] = signature


def receipt(output, returncode, input_hashes):
    checkpoint_files = [p for p in (output / "checkpoints").rglob("*") if p.is_file()]
    exit_path = output / "exit.json"
    completed = (
        returncode == 0
        and exit_path.exists()
        and json.loads(exit_path.read_text()).get("training_completed") is True
        and (output / "preflight.json").exists()
        and bool(checkpoint_files)
    )
    restore_path = output / "restore-check.json"
    restored = (
        completed
        and restore_path.exists()
        and json.loads(restore_path.read_text()).get("restore_verified") is True
    )
    return {
        "completed": completed,
        "returncode": returncode,
        "inputs": input_hashes,
        "checkpoint_files": {str(p.relative_to(output)): file_hash(p) for p in checkpoint_files},
        "restore_verified": bool(restored),
        "note": "Functional restore is reported separately; answer quality remains unverified.",
    }


def main():
    from google.cloud import storage

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bundle-uri", "bundle-sha256", "snapshot-uri", "snapshot-sha256", "output-uri"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--mode", choices=["smoke", "train", "restore-check"], default="smoke")
    parser.add_argument("--workdir", type=Path, default=Path("/workspace/.local/writer"))
    args = parser.parse_args()
    if os.environ.get("HEALTHOPS_WANDB_SECRET_VERSION"):
        from writer_dpo.tracking import inject_wandb_secret

        inject_wandb_secret(os.environ["HEALTHOPS_WANDB_SECRET_VERSION"])
    for digest in (args.bundle_sha256, args.snapshot_sha256):
        if not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError("Input manifest SHA-256 is required")
    inputs = [gcs_path(args.bundle_uri), gcs_path(args.snapshot_uri)]
    destination = gcs_path(args.output_uri)
    for bucket, prefix in inputs:
        if destination[0] == bucket and (
            destination[1] == prefix
            or destination[1].startswith(prefix + "/")
            or prefix.startswith(destination[1] + "/")
        ):
            raise ValueError("Outputs must not overlap immutable inputs")
    args.workdir.mkdir(parents=True, exist_ok=False)
    os.environ["HEALTHOPS_RUN_IDENTITY"] = args.output_uri.rstrip("/")
    output = args.workdir / "output"
    client = storage.Client()
    client.bucket(destination[0]).blob(destination[1] + "/claimed.json").upload_from_string(
        json.dumps({"mode": args.mode, "claimed_at": time.time()}),
        content_type="application/json",
        if_generation_match=0,
    )
    process = None
    previous = {}
    code = 1
    started = time.monotonic()

    def interrupted(signum, frame):
        raise InterruptedError(f"Worker received signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        fetch_manifest(
            client, args.bundle_uri, args.bundle_sha256, args.workdir / "bundle", "manifest.json"
        )
        fetch_manifest(
            client,
            args.snapshot_uri,
            args.snapshot_sha256,
            args.workdir / "snapshot",
            "healthops-snapshot.json",
        )
        command = [
            "uv",
            "run",
            "--frozen",
            "python",
            "-m",
            "writer_dpo.launch",
            "--bundle",
            str(args.workdir / "bundle"),
            "--snapshot",
            str(args.workdir / "snapshot"),
            "--nemo-root",
            "/opt/nemo-rl",
            "--output",
            str(output),
            "--mode",
            args.mode,
            "--execute",
        ]
        process = subprocess.Popen(command, cwd="/opt/nemo-rl", start_new_session=True)
        while process.poll() is None:
            if time.monotonic() - started > 6600:
                raise TimeoutError("Worker execution budget exhausted; preserving outputs")
            upload_results(client, output, args.output_uri, previous)
            time.sleep(15)
        code = process.returncode
    finally:
        # Ignore repeat termination while preserving logs and partial checkpoints.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if process is not None and process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        output.mkdir(parents=True, exist_ok=True)
        result = receipt(
            output, code, {"bundle": args.bundle_sha256, "snapshot": args.snapshot_sha256}
        )
        write_json(output / "receipt.json", result)
        # Re-upload all output files after the process exits; earlier copies may be partial.
        upload_results(client, output, args.output_uri, {})
        client.bucket(destination[0]).blob(destination[1] + "/receipt.json").upload_from_filename(
            output / "receipt.json"
        )
    if not result["completed"]:
        raise SystemExit(code or 1)


if __name__ == "__main__":
    main()
