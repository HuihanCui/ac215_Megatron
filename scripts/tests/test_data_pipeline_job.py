"""The Vertex AI job specs of the cloud data pipeline: bucket paths, stage environment,
refusals for missing or unsafe settings, and the env template that run.sh reads."""

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "src/deployment/data-pipeline/render_job.py"
spec = importlib.util.spec_from_file_location("render_job", PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

BASE = {
    "BUCKET": "bucket",
    "GIT_COMMIT": "abc1234",
    "IMAGE": "us-east4-docker.pkg.dev/p/healthops/data-synthesizer:abc1234",
    "SERVICE_ACCOUNT": "job@p.iam.gserviceaccount.com",
    "RAW_DATA_VERSION": "raw-v2",
    "CANONICAL_DATA_VERSION": "canonical-v0.2",
    "SYNTHETIC_DATA_VERSION": "synthetic-v0.3",
    "CONTEXT_LLM_BASE_URL": "https://llm-abc.a.run.app",
    "CONTEXT_LLM_API_KEY": "secret",
    "CONTEXT_LLM_CONCURRENCY": "48",
}


def _env(stage, **overrides):
    text = module.render(stage, {**BASE, **overrides})
    doc = yaml.safe_load(text)
    pool = doc["workerPoolSpecs"][0]
    return doc, pool, {e["name"]: e["value"] for e in pool["containerSpec"]["env"]}


def test_every_stage_reads_and_writes_the_bucket_with_its_own_image_and_versions():
    expected = {
        "synthea": {"OUTPUT_DATA_VERSION": "raw-v2"},
        "collect": {"OUTPUT_DATA_VERSION": "raw-v2", "BIDSLEEP_INCLUDE_MOTION": "false"},
        "process": {"INPUT_DATA_VERSION": "raw-v2", "OUTPUT_DATA_VERSION": "canonical-v0.2"},
        "synthesize": {
            "INPUT_DATA_VERSION": "canonical-v0.2",
            "OUTPUT_DATA_VERSION": "synthetic-v0.3",
            "CONTEXT_LLM_BASE_URL": "https://llm-abc.a.run.app",
            "CONTEXT_LLM_API_KEY": "secret",
            "CONTEXT_LLM_CONCURRENCY": "48",
        },
    }
    assert module.ORDER == list(expected)
    for stage, values in expected.items():
        doc, pool, env = _env(stage)
        assert doc["serviceAccount"] == BASE["SERVICE_ACCOUNT"]
        assert pool["containerSpec"]["imageUri"] == BASE["IMAGE"]
        assert pool["replicaCount"] == 1 and pool["diskSpec"]["bootDiskSizeGb"] >= 100
        assert env["DATA_ROOT"] == "/gcs/bucket/data"
        assert env["CONFIG_DIR"] == "/gcs/bucket/configs/abc1234"
        assert env["GIT_COMMIT"] == "abc1234" and env["HOME"] == "/tmp"
        for name, value in values.items():
            assert env[name] == value
    assert _env("synthea")[2]["JAVA_TOOL_OPTIONS"] == "-Xmx32g"
    assert "CONTEXT_LLM_API_KEY" not in _env("process")[2]  # only the synthesizer gets the key


def test_machine_disk_and_timeout_have_stage_defaults_and_overrides():
    doc, pool, _ = _env("synthea")
    assert pool["machineSpec"]["machineType"] == "n1-highmem-8"
    assert pool["diskSpec"]["bootDiskSizeGb"] == 200 and doc["scheduling"]["timeout"] == "172800s"
    doc, pool, env = _env(
        "synthea", MACHINE_TYPE_SYNTHEA="n1-highmem-16", DISK_GB_SYNTHEA="300",
        TIMEOUT_SECONDS="3600", SYNTHEA_JAVA_OPTIONS="-Xmx64g",
    )  # fmt: skip
    assert pool["machineSpec"]["machineType"] == "n1-highmem-16"
    assert pool["diskSpec"]["bootDiskSizeGb"] == 300 and doc["scheduling"]["timeout"] == "3600s"
    assert env["JAVA_TOOL_OPTIONS"] == "-Xmx64g"
    assert _env("collect")[1]["machineSpec"]["machineType"] == "n1-standard-4"


@pytest.mark.parametrize(
    "stage, change, message",
    [
        ("synthesize", {"CONTEXT_LLM_BASE_URL": "http://host.docker.internal:11434"}, "reachable"),
        ("synthesize", {"CONTEXT_LLM_BASE_URL": "http://127.0.0.1:8000"}, "reachable"),
        ("synthesize", {"CONTEXT_LLM_BASE_URL": "llm.example"}, "reachable"),
        ("synthesize", {"CONTEXT_LLM_API_KEY": ""}, "CONTEXT_LLM_API_KEY"),
        ("synthesize", {"SYNTHETIC_DATA_VERSION": "raw-v3"}, "synthetic version"),
        ("process", {"CANONICAL_DATA_VERSION": "canonical-0.2"}, "canonical version"),
        ("synthea", {"RAW_DATA_VERSION": ""}, "RAW_DATA_VERSION"),
        ("synthea", {"BUCKET": " "}, "BUCKET"),
        ("synthea", {"SERVICE_ACCOUNT": ""}, "SERVICE_ACCOUNT"),
        ("synthea", {"IMAGE": ""}, "IMAGE"),
        ("nope", {}, "unknown stage"),
    ],
)
def test_render_refuses_missing_or_unsafe_settings(stage, change, message):
    with pytest.raises(ValueError, match=message):
        module.render(stage, {**BASE, **change})


def test_vm_endpoint_over_plain_http_is_accepted():
    _, _, env = _env("synthesize", CONTEXT_LLM_BASE_URL="http://34.1.2.3:8000")
    assert env["CONTEXT_LLM_BASE_URL"] == "http://34.1.2.3:8000"


def test_empty_optional_values_are_dropped_not_sent_empty():
    _, _, env = _env("synthesize", CONTEXT_LLM_CONCURRENCY="")
    assert "CONTEXT_LLM_CONCURRENCY" not in env  # Vertex rejects empty env values
    assert all(value for value in env.values())


def test_main_prints_a_spec_or_a_readable_error(monkeypatch, capsys):
    for key, value in BASE.items():
        monkeypatch.setenv(key, value)
    assert module.main(["render_job.py", "synthesize"]) == 0
    assert "imageUri" in capsys.readouterr().out
    monkeypatch.setenv("CONTEXT_LLM_API_KEY", "")
    assert module.main(["render_job.py", "synthesize"]) == 1
    assert "CONTEXT_LLM_API_KEY" in capsys.readouterr().err
    assert module.main(["render_job.py"]) == 2


def test_env_template_names_every_setting_the_runner_needs():
    template = (PATH.parent / "data-pipeline.env.example").read_text()
    keys = {line.split("=")[0] for line in template.splitlines() if "=" in line and line[0] != "#"}
    assert keys >= {
        "PROJECT", "REGION", "BUCKET", "REPOSITORY", "SERVICE_ACCOUNT", "RAW_DATA_VERSION",
        "CANONICAL_DATA_VERSION", "SYNTHETIC_DATA_VERSION", "CONTEXT_LLM_BASE_URL",
        "CONTEXT_LLM_API_KEY",
    }  # fmt: skip
    assert "CONTEXT_LLM_API_KEY=\n" in template  # the key is never filled in the template
    runner = (PATH.parent / "run.sh").read_text()
    assert "need_yes" in runner and "submit) need_yes" in runner and "build) need_yes" in runner
