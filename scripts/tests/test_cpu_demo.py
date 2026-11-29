"""The default demo must not depend on private host mounts or a host model daemon."""

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_cpu_compose_is_isolated_and_uses_full_models():
    services = yaml.safe_load((ROOT / "compose.web-demo-cpu.yml").read_text())["services"]
    model = services["demo-ollama"]
    assert "ports" not in model
    assert "devices" not in model
    assert model["environment"]["OLLAMA_MAX_LOADED_MODELS"] == "1"
    api = services["demo-api"]
    assert api["volumes"][0]["type"] == "volume"
    env = api["environment"]
    assert env["HEALTHOPS_ASSISTANT_MODEL_BASE_URL"] == "http://demo-ollama:11434"
    assert env["HEALTHOPS_ASSISTANT_NARRATIVE_ENABLED"] == "true"
    assert env["HEALTHOPS_ASSISTANT_WRITER_MODEL_NAME"].endswith("step32:q4_K_M")
    assert int(env["HEALTHOPS_ASSISTANT_DEADLINE_SECONDS"]) < int(
        services["web-frontend"]["environment"]["HEALTHOPS_WEB_API_TIMEOUT_SECONDS"]
    )


def test_release_lock_has_exact_accepted_models_and_small_release_segments():
    lock = json.loads((ROOT / "src/api-service/healthops/demo-artifacts.json").read_text())
    files = {item["path"]: item for item in lock["files"]}
    assert files["reconciliation/transformer.pt"]["sha256"] == (
        "aa0ade6eaac5c5c8f03a235268442afa66f38e90a630782517727e6c655c5fef"
    )
    writer = files[
        "ollama/manifests/registry.ollama.ai/library/healthops-writer-focused16-step32/q4_K_M"
    ]
    assert writer["sha256"] == "bc05fa43cc211a45dc0e6385f920abde7a2410c0865e35f3dcf8b0725d7d9251"
    for item in files.values():
        assert sum(p["size"] for p in item["parts"]) == item["size"]
        for part in item["parts"]:
            assert part["url"].startswith("https://")
            if "github.com/" in part["url"]:
                assert part["size"] < 2 * 1024**3
