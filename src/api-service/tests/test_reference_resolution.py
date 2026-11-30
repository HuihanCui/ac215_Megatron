"""Targeted regressions for precise project knowledge, scope and concise evidence."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

from healthops.assistant.toolbox import (
    KnowledgeContext,
    ReferenceLookupParams,
    lookup_reference_tool,
)
from healthops.knowledge.resolution import SCOPES, focused_excerpt, resolve_scope
from healthops.tools.daily_summary import DEFINITIONS


def lookup(query, knowledge=None, session=None, **kwargs):
    return lookup_reference_tool(
        session,
        UUID(int=1),
        ReferenceLookupParams(query=query, **kwargs),
        knowledge,
    )


def test_screenshot_warning_uses_authoritative_definition_without_embedding_or_db():
    session = Mock()
    result = lookup("What does the card warning overlapping_intervals mean?", session=session)
    assert len(result.references) == 1
    passage = result.references[0]
    assert passage.text == DEFINITIONS["warning:overlapping_intervals"]
    assert len(passage.text) < 400
    assert "daily_summary.py" in passage.url
    assert "ECG" not in passage.text and "sparse_window" not in passage.text
    session.execute.assert_not_called()


@pytest.mark.parametrize("query", ["Explain overlapping intervals", "mean of recorded samples"])
def test_definition_aliases_work_with_embedding_dependency_absent(query):
    result = lookup(query)
    assert result.references and not result.warnings


def test_unknown_warning_does_not_fall_through_to_medical_corpus():
    embedder = Mock()
    result = lookup("Explain warning invented_warning_code", KnowledgeContext(embedder))
    assert not result.references
    assert result.warnings == ["unknown_project_definition"]
    embedder.embed.assert_not_called()


def hit(source, text, section="Meaning", similarity=0.9):
    return SimpleNamespace(
        similarity=similarity,
        chunk=SimpleNamespace(
            source_id=source,
            source_title="Synthetic reference",
            publisher="Project",
            url="https://example.test/source",
            license="Project licence",
            section=section,
            page=None,
            quote_limit_chars=1800,
            text=text,
        ),
    )


def test_scoped_search_filters_before_top_k_and_does_not_return_duplicate_sources(monkeypatch):
    from healthops.knowledge import store

    search = Mock(
        return_value=[
            hit("own-reconciliation", "Model accuracy is not proven by proximity to an estimate."),
            hit("own-reconciliation", "Model accuracy has not been clinically validated."),
        ]
    )
    monkeypatch.setattr(store, "search", search)
    embedder = SimpleNamespace(embed=lambda _: [[0.0]], model="synthetic")
    result = lookup(
        "Does the reconciliation model establish device accuracy?",
        KnowledgeContext(embedder),
        scope="heart",
    )
    assert search.call_args.args[-1] == SCOPES["reconciliation"]
    assert len(result.references) == 1
    assert "not proven" in result.references[0].text


def test_high_similarity_but_no_topic_overlap_is_not_an_answer(monkeypatch):
    from healthops.knowledge import store

    monkeypatch.setattr(
        store,
        "search",
        lambda *_: [
            hit(
                "own-statistical-definitions",
                "An unrelated description of rainfall.",
                similarity=0.99,
            )
        ],
    )
    embedder = SimpleNamespace(embed=lambda _: [[0.0]], model="synthetic")
    result = lookup("Explain missing measurements", KnowledgeContext(embedder))
    assert not result.references and "no_reference_found" in result.warnings


def test_excerpt_preserves_negation_and_does_not_join_distant_sentences():
    relevant = "A model interval is not a guarantee of calibrated coverage for real users."
    text = "Unrelated introductory sentence. " * 30 + relevant + " Other material. " * 30
    excerpt = focused_excerpt(text, "model interval calibrated coverage", 150)
    assert excerpt == relevant and excerpt in text


def test_scope_does_not_send_project_warnings_to_textbooks():
    assert resolve_scope("warning about overlapping intervals", "heart") == "project"
    assert resolve_scope("Why are Apple and Google channels different?") == "channels"
    assert resolve_scope("How much sleep do guidelines recommend?") == "sleep"
    assert resolve_scope("What is a typical heart rate in textbooks?") == "heart"


def test_source_and_total_character_budgets_apply_to_selected_evidence(monkeypatch):
    from healthops.knowledge import store

    sources = SCOPES["sleep"]
    rows = [hit(source, "Sleep " + "x" * 800) for source in sources]
    for row in rows:
        row.chunk.quote_limit_chars = 300
    monkeypatch.setattr(store, "search", lambda *_: rows)
    embedder = SimpleNamespace(embed=lambda _: [[0.0]], model="synthetic")
    result = lookup("sleep duration", KnowledgeContext(embedder))
    assert len(result.references) == 2
    assert sum(len(r.text) for r in result.references) <= 600
    assert all(len(r.text) <= 300 for r in result.references)


def test_long_warning_identifier_does_not_include_its_shorter_generic_definition():
    result = lookup("What does daily_summary_not_used mean?")
    assert [r.section for r in result.references] == ["daily_summary_not_used"]


def test_product_channel_scope_excludes_general_vendor_health_advice():
    scope = resolve_scope("Why are Apple and Google shown as separate lines?", "devices")
    assert SCOPES[scope] == ("own-channels-and-hrv",)
    assert resolve_scope("Explain HRV SDNN and RMSSD by channel") == "devices"


def test_estimate_accuracy_paraphrase_stays_in_model_documentation():
    assert (
        resolve_scope("Does being closer to the estimate prove device accuracy?")
        == "reconciliation"
    )


def test_unknown_identifier_cannot_match_a_known_prefix():
    result = lookup("What does warning daily_summary_invented mean?")
    assert not result.references
    assert result.warnings == ["unknown_project_definition"]
