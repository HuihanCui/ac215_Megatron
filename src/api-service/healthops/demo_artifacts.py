"""Install pinned demo artifacts into Docker volumes; never substitute another model."""

import hashlib
import json
import os
import time
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from urllib.request import urlopen

LOCK = Path(__file__).with_name("demo-artifacts.json")
CHUNK = 8 * 1024 * 1024


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(CHUNK), b""):
            result.update(data)
    return result.hexdigest()


def download_url(url):
    """A local mirror is for offline verification; hashes remain mandatory."""
    origin = os.getenv("HEALTHOPS_DEMO_ARTIFACT_ORIGIN", "")
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme != "https" and not (
            parsed.scheme == "http"
            and parsed.hostname in {"localhost", "127.0.0.1", "host.docker.internal"}
        ):
            raise ValueError("Artifact mirror must use HTTPS or a local test host")
        return origin.rstrip("/") + "/" + url.rsplit("/", 1)[-1]
    if urlsplit(url).scheme != "https":
        raise ValueError("Public artifacts require HTTPS")
    return url


def install(root, entry):
    relative = PurePosixPath(entry["path"])
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or relative.parts[0] not in {"ollama", "reconciliation"}
    ):
        raise ValueError("Invalid artifact path")
    target = root / relative
    if (
        target.is_file()
        and target.stat().st_size == entry["size"]
        and digest(target) == entry["sha256"]
    ):
        print(f"Verified cache: {relative}", flush=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".download")
    # Each successful segment survives a retry within this run, without a second large copy.
    with temporary.open("wb") as stream:
        for part in entry["parts"]:
            offset = stream.tell()
            for attempt in range(3):
                stream.seek(offset)
                stream.truncate()
                sha = hashlib.sha256()
                remaining = part["size"]
                try:
                    print(
                        f"Downloading {relative} ({part['size']} bytes), attempt {attempt + 1}",
                        flush=True,
                    )
                    with urlopen(download_url(part["url"]), timeout=60) as response:
                        while remaining:
                            data = response.read(min(CHUNK, remaining))
                            if not data:
                                raise ValueError("Truncated artifact")
                            stream.write(data)
                            sha.update(data)
                            remaining -= len(data)
                        if response.read(1) or sha.hexdigest() != part["sha256"]:
                            raise ValueError("Artifact size or SHA-256 mismatch")
                    break
                except (OSError, ValueError):
                    if attempt == 2:
                        raise ValueError(
                            f"Could not verify {relative}; rerun after checking network and storage"
                        ) from None
                    time.sleep(attempt + 1)
    if temporary.stat().st_size != entry["size"] or digest(temporary) != entry["sha256"]:
        raise ValueError("Assembled artifact checksum mismatch")
    temporary.chmod(0o644)
    temporary.replace(target)


def prepare(root, lock, *, reconciliation_only=False):
    entries = lock["files"]
    if lock["version"] != 1 or len({e["path"] for e in entries}) != len(entries):
        raise ValueError("Invalid artifact lock")
    if reconciliation_only:
        entries = [entry for entry in entries if entry["path"].startswith("reconciliation/")]
        if not entries:
            raise ValueError("Missing reconciliation artifacts")
    # Ollama cannot discover an incomplete model: write its manifest only after every blob.
    ordered = sorted(entries, key=lambda e: "/manifests/" in e["path"])
    for entry in ordered:
        install(root, entry)
    print(f"Verified {len(entries)} demo artifacts.", flush=True)


if __name__ == "__main__":
    try:
        prepare(
            Path(os.getenv("HEALTHOPS_DEMO_ARTIFACT_ROOT", "/artifacts")),
            json.loads(LOCK.read_text()),
            reconciliation_only=os.getenv("HEALTHOPS_DEMO_RECONCILIATION_ONLY") == "true",
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(
            f"Demo artifact preparation failed ({type(exc).__name__}). "
            "No model substitution was made.",
            flush=True,
        )
        raise SystemExit(1) from None
