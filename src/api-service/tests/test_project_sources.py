"""Authenticated project-source snapshots, with no URL fetching or arbitrary file reads."""

import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session

from healthops.knowledge.project_sources import project_source
from healthops.models import ReferenceChunk

ROOT = "https://github.com/HuihanCui/ac215_Megatron/blob/milestone4/"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://169.254.169.254/",
        ROOT + ".env",
        ROOT + "knowledge/own/../../.env",
        "https://example.test/paper",
        ROOT + "knowledge/own/reconciliation.md?token=secret",
    ],
)
def test_rejects_non_project_sources_without_database_access(url):
    assert project_source(None, url) is None


def test_running_definitions_do_not_need_github_or_the_vector_database():
    result = project_source(None, ROOT + "src/api-service/healthops/tools/daily_summary.py")
    assert result["origin"] == "Definitions used by this running API"
    assert any(s["heading"] == "warning:overlapping_intervals" for s in result["sections"])


@pytest.mark.integration
def test_source_endpoint_requires_auth_and_returns_only_indexed_project_document(
    client, credentials, engine
):
    url = ROOT + "knowledge/own/reconciliation.md"
    with Session(engine) as session:
        session.execute(
            delete(ReferenceChunk).where(ReferenceChunk.source_id == "own-reconciliation")
        )
        session.add(
            ReferenceChunk(
                source_id="own-reconciliation",
                source_title="Synthetic model documentation",
                publisher="HealthOps project",
                url=url,
                license="Project licence",
                allowed_use="quotation",
                quote_limit_chars=600,
                section="Limitations",
                chunk_index=0,
                text="Synthetic models are not ground truth.",
                topics="model",
                embedding_model="test",
                embedding=[1.0] + [0.0] * 767,
            )
        )
        session.commit()
    endpoint = "/v1/knowledge/project-source"
    assert client.get(endpoint, params={"url": url}).status_code == 401
    response = client.get(endpoint, params={"url": url}, headers=credentials[0])
    assert response.status_code == 200
    assert response.json()["sections"] == [
        {"heading": "Limitations", "text": "Synthetic models are not ground truth."}
    ]
    assert (
        client.get(endpoint, params={"url": ROOT + ".env"}, headers=credentials[0]).status_code
        == 404
    )
