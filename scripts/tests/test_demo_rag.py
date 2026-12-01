"""Demo ingestion must select the isolated synthetic database and an explicit embedder."""

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_demo_rag_service_does_not_inherit_the_personal_database():
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    ingest = services["demo-rag-ingest"]
    env = ingest["environment"]
    assert env["HEALTHOPS_DATA_MODE"] == "synthetic"
    assert "@demo-db:5432/healthops_web_demo" in env["HEALTHOPS_DATABASE_URL"]
    assert "--synthetic-demo" in ingest["command"][-1]
    assert set(ingest["depends_on"]) == {"demo-migrate"}
    assert ingest["command"] == [
        "python",
        "scripts/knowledge/ingest.py",
        "--only",
        "own",
        "--synthetic-demo",
    ]
    assert (
        env["HEALTHOPS_KNOWLEDGE_EMBEDDING_BASE_URL"]
        == services["demo-api"]["environment"]["HEALTHOPS_KNOWLEDGE_EMBEDDING_BASE_URL"]
    )


@pytest.mark.parametrize(
    "mode,url",
    [
        ("personal", "postgresql+psycopg://user:password@demo-db/healthops_web_demo"),
        ("synthetic", "postgresql+psycopg://user:password@db/healthops"),
        ("synthetic", "postgresql+psycopg://user:password@demo-db/personal"),
    ],
)
def test_demo_ingestion_rejects_wrong_target_before_connecting(monkeypatch, mode, url):
    from healthops.config import Settings

    path = ROOT / "src/api-service/scripts/knowledge/ingest.py"
    spec = importlib.util.spec_from_file_location("demo_knowledge_ingest", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", [str(path), "--synthetic-demo"])
    monkeypatch.setattr(module, "Settings", lambda: Settings(data_mode=mode, database_url=url))
    monkeypatch.setattr(module, "build_engine", lambda *_: pytest.fail("database was accessed"))
    with pytest.raises(SystemExit, match="isolated demo-db"):
        module.main()
