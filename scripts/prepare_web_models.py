"""Prepare the local demo's Ollama models without contacting cloud infrastructure.

The custom Writer is a verified, separately distributed artifact, not a public base model.
Set WEB_DEMO_WRITER_BUNDLE to an exported Ollama model directory when it is not installed.
"""

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
WRITER = "healthops-writer-focused16-step32:q4_K_M"
MANIFEST_SHA = "bc05fa43cc211a45dc0e6385f920abde7a2410c0865e35f3dcf8b0725d7d9251"
MANIFEST_PATH = Path(
    "manifests/registry.ollama.ai/library/healthops-writer-focused16-step32/q4_K_M"
)


def request_json(base, path):
    with build_opener(ProxyHandler({})).open(
        Request(base + path), timeout=10
    ) as response:
        return json.load(response)


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def install_writer(bundle, destination):
    """Validate the entire artifact before modifying the Ollama store; publish manifest last."""
    manifest = bundle / MANIFEST_PATH
    if not manifest.is_file() or digest(manifest) != MANIFEST_SHA:
        raise ValueError(
            "Writer bundle manifest does not match the verified Step 32 release."
        )
    data = json.loads(manifest.read_text())
    blobs = []
    for item in [data["config"], *data["layers"]]:
        expected = item["digest"].removeprefix("sha256:")
        if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            raise ValueError("Invalid Writer blob digest.")
        source = bundle / "blobs" / ("sha256-" + expected)
        if not source.is_file() or digest(source) != expected:
            raise ValueError("Writer bundle has a missing or corrupted blob.")
        blobs.append(source)
    for source in blobs:
        target = destination / "blobs" / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and digest(target) == source.name.removeprefix("sha256-"):
            continue
        temporary = target.with_suffix(".web-demo-tmp")
        shutil.copyfile(source, temporary)
        temporary.replace(target)
    target = destination / MANIFEST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".web-demo-tmp")
    shutil.copyfile(manifest, temporary)
    temporary.replace(target)


def prepare():
    subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    config = json.loads(
        subprocess.check_output(
            [
                "docker",
                "compose",
                "--profile",
                "web-demo",
                "config",
                "--format",
                "json",
            ],
            cwd=ROOT,
        )
    )
    environment = config["services"]["demo-api"]["environment"]
    base = environment["HEALTHOPS_ASSISTANT_MODEL_BASE_URL"].rstrip("/")
    host = urlsplit(base).hostname
    local = base == "http://host.docker.internal:11434" or base in {
        "http://127.0.0.1:11434",
        "http://localhost:11434",
    }
    if host == "host.docker.internal":
        base = base.replace("host.docker.internal", "127.0.0.1")
    binary = shutil.which("ollama")
    try:
        tags = request_json(base, "/api/tags")
    except (OSError, URLError):
        if not local or not binary:
            raise ValueError(
                "Ollama is unavailable. Install Ollama for the local demo or start the configured endpoint."
            ) from None
        logs = ROOT / ".local" / "web-demo"
        logs.mkdir(parents=True, exist_ok=True)
        with (logs / "ollama.log").open("ab") as log:
            process = subprocess.Popen(
                [binary, "serve"],
                stdout=log,
                stderr=log,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"},
            )
        (logs / "ollama.pid").write_text(str(process.pid))
        for _ in range(60):
            try:
                tags = request_json(base, "/api/tags")
                break
            except (OSError, URLError):
                time.sleep(1)
        else:
            raise ValueError(
                "Ollama did not become ready; inspect .local/web-demo/ollama.log."
            )
    installed = {m["name"]: m["digest"] for m in tags["models"]}
    writer = environment["HEALTHOPS_ASSISTANT_WRITER_MODEL_NAME"]
    enabled = (
        str(environment["HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED"]).lower() == "true"
    )
    if enabled:
        if writer != WRITER:
            raise ValueError("The MS4 demo requires the verified Step 32 Writer name.")
        if installed.get(writer) != MANIFEST_SHA:
            if writer in installed:
                raise ValueError(
                    "Installed Writer has the wrong digest; refusing to label it Step 32."
                )
            bundle = Path(
                os.getenv(
                    "WEB_DEMO_WRITER_BUNDLE", str(ROOT / ".local/models/writer-step32")
                )
            )
            if not local or not binary:
                raise ValueError(
                    "Install the verified Writer on the configured Ollama server first."
                )
            print(
                "Importing the verified Step 32 Writer from the local artifact bundle.",
                flush=True,
            )
            install_writer(
                bundle,
                Path(os.getenv("OLLAMA_MODELS", str(Path.home() / ".ollama/models"))),
            )
            if {
                m["name"]: m["digest"]
                for m in request_json(base, "/api/tags")["models"]
            }.get(writer) != MANIFEST_SHA:
                raise ValueError(
                    "Writer import not visible. Check the server's OLLAMA_MODELS directory."
                )
    if "qwen3:8b" not in installed:
        if not local or not binary:
            raise ValueError("Install qwen3:8b on the configured Ollama server first.")
        print("Downloading the public qwen3:8b model (several GB).", flush=True)
        subprocess.run(
            [binary, "pull", "qwen3:8b"],
            check=True,
            env={**os.environ, "OLLAMA_HOST": base},
        )
    print(
        "Models ready: qwen3:8b"
        + (
            " + verified Step 32 Writer."
            if enabled
            else " (Writer explicitly disabled)."
        )
    )


if __name__ == "__main__":
    try:
        prepare()
    except ValueError as exc:
        print(f"Model preparation failed: {exc}")
        print("See src/web-frontend/README.md for the verified Writer bundle layout.")
        raise SystemExit(1) from None
    except (OSError, KeyError, subprocess.CalledProcessError):
        # Avoid printing endpoint credentials or arbitrary subprocess exception payloads.
        print(
            "Model preparation failed. Check Docker/Ollama and the verified Writer bundle. See src/web-frontend/README.md."
        )
        raise SystemExit(1) from None
