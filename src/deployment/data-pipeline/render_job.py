"""Render the Vertex AI custom job spec for one stage of the data pipeline (used by run.sh).

    python3 render_job.py <stage>      # stage: synthea | collect | process | synthesize

Settings come from the environment (run.sh exports .local/cloud/data-pipeline.env plus the
image tag, Git commit and the context LLM endpoint). The container is the stage's own image
(src/<service>/Dockerfile, the one Compose runs); it sees the bucket at /gcs/<bucket>, so
DATA_ROOT and CONFIG_DIR point there and every output lands in gs://<bucket>/data/, where
`make train-vertex` and `make pipeline` read it. Only the standard library: this runs on the
operator's machine next to gcloud, not in a service image.
"""

from __future__ import annotations

import json
import os
import re
import sys

VERSION = re.compile(r"^(raw|canonical|synthetic)-v\d+(\.\d+)*$")

STAGES = {
    "synthea": {
        "service": "synthea-generator",
        "machine": "n1-highmem-8",
        "disk_gb": 200,  # Synthea exports every CSV table to a scratch folder before the move
        "env": {
            "OUTPUT_DATA_VERSION": "RAW_DATA_VERSION",
            "JAVA_TOOL_OPTIONS": "SYNTHEA_JAVA_OPTIONS",
        },
    },
    "collect": {
        "service": "data-collector",
        "machine": "n1-standard-4",
        "disk_gb": 100,
        "env": {
            "OUTPUT_DATA_VERSION": "RAW_DATA_VERSION",
            "BIDSLEEP_INCLUDE_MOTION": "BIDSLEEP_INCLUDE_MOTION",
            "DOWNLOAD_WORKERS": "DOWNLOAD_WORKERS",
        },
    },
    "process": {
        "service": "data-processor",
        "machine": "n1-highmem-4",
        "disk_gb": 100,
        "env": {
            "INPUT_DATA_VERSION": "RAW_DATA_VERSION",
            "OUTPUT_DATA_VERSION": "CANONICAL_DATA_VERSION",
        },
    },
    "synthesize": {
        "service": "data-synthesizer",
        "machine": "n1-highmem-8",
        "disk_gb": 100,
        "env": {
            "INPUT_DATA_VERSION": "CANONICAL_DATA_VERSION",
            "OUTPUT_DATA_VERSION": "SYNTHETIC_DATA_VERSION",
            "CONTEXT_LLM_BASE_URL": "CONTEXT_LLM_BASE_URL",
            "CONTEXT_LLM_API_KEY": "CONTEXT_LLM_API_KEY",
            "CONTEXT_LLM_CONCURRENCY": "CONTEXT_LLM_CONCURRENCY",
        },
    },
}
ORDER = list(STAGES)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "host.docker.internal"}
DEFAULTS = {
    "SYNTHEA_JAVA_OPTIONS": "-Xmx32g",
    "BIDSLEEP_INCLUDE_MOTION": "false",
    "DOWNLOAD_WORKERS": "8",
    "LOG_LEVEL": "INFO",
    "TIMEOUT_SECONDS": "172800",  # 48 h; Vertex allows up to 7 days
}


def _required(env: dict, key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        raise ValueError(f"{key} is required")
    return value


def _version(env: dict, key: str, stage: str) -> str:
    value = _required(env, key)
    if not VERSION.match(value) or not value.startswith(f"{stage}-"):
        raise ValueError(f"{key}={value!r} is not a {stage} version (e.g. {stage}-v1)")
    return value


def job_env(stage: str, env: dict) -> dict[str, str]:
    """Environment of the container for `stage`; empty values are dropped, invalid ones refused."""
    spec = STAGES[stage]
    bucket = _required(env, "BUCKET")
    commit = _required(env, "GIT_COMMIT")
    values = {
        "DATA_ROOT": f"/gcs/{bucket}/data",
        "CONFIG_DIR": f"/gcs/{bucket}/configs/{commit}",
        "GIT_COMMIT": commit,
        "LOG_LEVEL": env.get("LOG_LEVEL") or DEFAULTS["LOG_LEVEL"],
        "HOME": "/tmp",
    }
    for name, source in spec["env"].items():
        if source.endswith("_DATA_VERSION"):
            values[name] = _version(env, source, source.split("_")[0].lower())
        else:
            values[name] = (env.get(source) or DEFAULTS.get(source) or "").strip()
    if stage == "synthesize":
        url = values["CONTEXT_LLM_BASE_URL"]
        host = url.split("://", 1)[1].split("/", 1)[0].split(":")[0] if "://" in url else ""
        if not url.startswith(("https://", "http://")) or not host or host in LOCAL_HOSTS:
            raise ValueError(
                "CONTEXT_LLM_BASE_URL must be the URL of the context LLM service reachable "
                "from a Vertex job (src/deployment/context-llm/deploy.sh url or vm.sh url)"
            )
        if not values["CONTEXT_LLM_API_KEY"]:
            raise ValueError("CONTEXT_LLM_API_KEY is required (API_KEY of the context LLM)")
    return {k: v for k, v in values.items() if v}


def render(stage: str, env: dict) -> str:
    """The custom job YAML for `gcloud ai custom-jobs create --config`."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}; one of {', '.join(ORDER)}")
    spec = STAGES[stage]
    image = _required(env, "IMAGE")
    account = _required(env, "SERVICE_ACCOUNT")
    machine = env.get(f"MACHINE_TYPE_{stage.upper()}") or spec["machine"]
    disk = int(env.get(f"DISK_GB_{stage.upper()}") or spec["disk_gb"])
    timeout = int(env.get("TIMEOUT_SECONDS") or DEFAULTS["TIMEOUT_SECONDS"])
    lines = [
        f"# Vertex AI custom job for the {stage} stage ({spec['service']}); rendered by run.sh.",
        f"serviceAccount: {json.dumps(account)}",
        "scheduling:",
        f"  timeout: {timeout}s",
        "workerPoolSpecs:",
        "  - machineSpec:",
        f"      machineType: {machine}",
        "    replicaCount: 1",
        "    diskSpec:",
        "      bootDiskType: pd-ssd",
        f"      bootDiskSizeGb: {disk}",
        "    containerSpec:",
        f"      imageUri: {json.dumps(image)}",
        "      env:",
    ]
    for name, value in job_env(stage, env).items():
        lines += [f"        - name: {name}", f"          value: {json.dumps(value)}"]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        return 2
    try:
        sys.stdout.write(render(argv[1], dict(os.environ)))
    except ValueError as exc:
        print(f"render_job: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
