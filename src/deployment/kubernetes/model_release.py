"""Bind an accepted reconciliation bundle to an immutable API image and Pod template."""

import copy
import importlib.util
import re
from pathlib import Path
from urllib.parse import urlsplit

from render import container_security, image_reference

ROOT = Path(__file__).resolve().parents[3]
MODEL_SHA = "healthops-model-sha256"
MODEL_URI = "healthops-model-bundle"
MODEL_VERSION = "healthops-model-version"
VOLUME = "reconciliation-model"
MOUNT = "/models/reconcile"
INIT = "install-reconciliation"


def bundle_uri(uri, *, local=False, folder=None):
    """Cloud releases require immutable GCS paths; kind may reference its local verified bundle."""
    parsed = urlsplit(uri)
    if local and parsed.scheme == "file":
        from urllib.parse import unquote

        path = Path(unquote(parsed.path))
        if (
            parsed.netloc
            or parsed.query
            or parsed.fragment
            or not path.is_absolute()
            or ".local" not in path.parts
            or path.resolve().as_uri() != uri
            or (folder is not None and path.resolve() != Path(folder).resolve())
        ):
            raise ValueError("Local bundle URI must identify the verified ignored directory")
        return {"uri": uri, "gcs_path": ""}
    if (
        parsed.scheme != "gs"
        or not re.fullmatch(r"[a-z0-9][a-z0-9._-]+", parsed.netloc)
        or not re.fullmatch(r"/pipelines/runs/ms5-[a-zA-Z0-9_-]+/promotion/?", parsed.path)
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Expected an immutable MS5 candidate bundle URI")
    return {"uri": uri.rstrip("/"), "gcs_path": "/gcs/" + parsed.netloc + parsed.path.rstrip("/")}


def verified_candidate(folder, *, commit, data_version, uri, local=False):
    """Repeat the producer's policy/provenance/hash checks at the deployment boundary."""
    location = bundle_uri(uri, local=local, folder=folder)
    spec = importlib.util.spec_from_file_location(
        "healthops_release_artifacts", ROOT / "src/ml-workflow/pipeline/artifacts.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manifest, _ = module.read_bundle(
        folder,
        ROOT / "src/model-training/training/promotion-policy-v1.json",
        expected_commit=commit,
        expected_data_version=data_version,
    )
    return {
        "version": manifest["model_version"],
        "sha256": manifest["sha256"]["transformer.pt"],
        "data_version": manifest["data_version"],
        "uri": location["uri"],
    }


def champion(template):
    return template.get("metadata", {}).get("annotations", {}).get(MODEL_SHA, "none")


def template_with_candidate(template, image, candidate):
    """Keep model bytes in a per-Pod volume; subsequent code-only releases retain its image.

    The init image is the candidate API image whose build loaded the exact bundled weights.
    It copies four fixed filenames without network access or credentials. The main API reads
    the volume; it cannot change it. A later API image update leaves this init image pinned.
    """
    image_reference(image, local=False)
    if not re.fullmatch(r"[a-f0-9]{64}", candidate["sha256"]):
        raise ValueError("Candidate requires a full artifact digest")
    result = copy.deepcopy(template)
    annotations = result.setdefault("metadata", {}).setdefault("annotations", {})
    annotations.update(
        {
            MODEL_SHA: candidate["sha256"],
            MODEL_URI: candidate["uri"],
            MODEL_VERSION: candidate["version"],
        }
    )
    pod = result["spec"]
    api = next(c for c in pod["containers"] if c["name"] == "api")
    api["image"] = image
    api["env"] = [
        item for item in api.get("env", []) if item["name"] != "HEALTHOPS_RECONCILE_MODEL_DIR"
    ] + [{"name": "HEALTHOPS_RECONCILE_MODEL_DIR", "value": MOUNT}]
    api["volumeMounts"] = [
        item for item in api.get("volumeMounts", []) if item["name"] != VOLUME
    ] + [{"name": VOLUME, "mountPath": MOUNT, "readOnly": True}]
    pod["volumes"] = [item for item in pod.get("volumes", []) if item["name"] != VOLUME] + [
        {"name": VOLUME, "emptyDir": {"sizeLimit": "1Gi"}}
    ]
    install = {
        "name": INIT,
        "image": image,
        "command": [
            "python",
            "-c",
            "import shutil; from pathlib import Path; "
            "[shutil.copyfile(Path('/app/models/reconcile')/name, "
            "Path('/models/reconcile')/name) "
            "for name in ('meta.json', 'transformer.pt', 'serving.json', 'evaluation.json')]",
        ],
        "securityContext": container_security(),
        "resources": {
            "requests": {"cpu": "50m", "memory": "64Mi"},
            "limits": {"cpu": "1", "memory": "128Mi"},
        },
        "volumeMounts": [{"name": VOLUME, "mountPath": MOUNT}],
    }
    pod["initContainers"] = [c for c in pod.get("initContainers", []) if c["name"] != INIT] + [
        install
    ]
    return result
