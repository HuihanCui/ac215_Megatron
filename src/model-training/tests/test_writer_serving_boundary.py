"""Exercise the training-side evidence/format boundary with synthetic records.

These mirrored modules enter replay and exported Writer bundles. Test their numerical and
provenance behavior here as well as byte parity with the live API, without importing its app.
"""

import copy
from pathlib import Path

import pytest

from writer_dpo.evidence_facts import enriched_packet
from writer_dpo.output_format import format_answer


def sleep_packet():
    return {
        "today": "2026-11-25",
        "sources": [
            {
                "evidence_id": "e1.healthkit",
                "provider": "healthkit",
                "kind": "daily_table",
                "metric": "sleep_duration",
                "unit": "s",
                "start_date": "2026-11-21",
                "end_date": "2026-11-24",
                "warnings": [],
                "days": [
                    {
                        "date": day,
                        "value": value,
                        "quality": "none" if value is None else "value",
                        "basis": "interval_total_sum",
                    }
                    for day, value in [
                        ("2026-11-21", "23370"),
                        ("2026-11-22", None),
                        ("2026-11-23", "23940"),
                        ("2026-11-24", "23100"),
                    ]
                ],
            }
        ],
    }


def test_exported_evidence_preserves_gaps_and_exact_endpoint_arithmetic():
    packet = sleep_packet()
    before = copy.deepcopy(packet)
    facts = enriched_packet(packet, "en")["sources"][0]["computed_facts"]
    assert packet == before
    assert facts["coverage"]["days_without_records"] == 1
    assert not facts["coverage"]["full_day_measurement_coverage_established"]
    assert facts["first_to_last"]["direction"] == "decrease"
    assert facts["first_to_last"]["absolute_change"] == "270"
    assert facts["between_available_readings"]["pattern"] == "fluctuating"
    assert facts["consecutive_calendar_day_transitions"] == {
        "increase": 0,
        "decrease": 1,
        "unchanged": 0,
    }
    assert facts["continuous_segments"][0]["start"]["date"] == "2026-11-23"
    repo = Path(__file__).resolve().parents[3]
    for name in ("evidence_facts.py", "output_format.py"):
        assert (repo / "src/model-training/writer_dpo" / name).read_bytes() == (
            repo / "src/api-service/healthops/assistant" / name
        ).read_bytes()


@pytest.mark.parametrize("invalid", ["duplicate", "quality"])
def test_invalid_exported_evidence_does_not_produce_a_trend(invalid):
    packet = sleep_packet()
    rows = packet["sources"][0]["days"]
    if invalid == "duplicate":
        rows[1]["date"] = rows[0]["date"]
    else:
        rows[0]["quality"] = "none"
    facts = enriched_packet(packet, "en")["sources"][0]["computed_facts"]
    assert facts["status"] == "unavailable_invalid_evidence"
    assert "first_to_last" not in facts


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_duration_is_rejected_before_writer_input(value):
    packet = sleep_packet()
    packet["sources"][0]["days"][0]["value"] = value
    with pytest.raises(ValueError, match="Duration must be finite"):
        enriched_packet(packet, "en")


def test_exported_formatting_keeps_ids_unknown_values_and_user_unit_choice():
    packet = sleep_packet()
    text = "HealthKit: 23370 seconds on 2026-11-21 [e1.healthkit]; 99999 seconds."
    formatted = format_answer(text, packet, "en")
    assert formatted.answer == (
        "Apple Health: about 6 hours 30 minutes on November 21, 2026 [e1.healthkit]; 99999 seconds."
    )
    assert formatted.warnings == ("unsupported_seconds_left_unchanged",)
    assert format_answer(formatted.answer, packet, "en").answer == formatted.answer
    exact = format_answer(
        "HealthKit: about 23370 seconds on 2026-11-21.",
        packet,
        "en",
        '{"user_dialogue":[{"role":"user","content":"Use ISO and exact seconds."}]}',
    )
    assert exact.answer == "Apple Health: 23370 seconds on 2026-11-21."
    protected = "`23370 seconds` https://example.test/2026-11-21 e1.healthkit"
    assert format_answer(protected, packet, "en").answer == protected


def test_reconciliation_distance_does_not_claim_device_accuracy():
    packet = {
        "sources": [
            {
                "kind": "reconciliation",
                "unit": "count",
                "readings": [
                    {"provider": "healthkit", "value": "100"},
                    {"provider": "google_health", "value": "120"},
                ],
                "model_estimate": {"q50": "110"},
            }
        ]
    }
    facts = enriched_packet(packet, "en")["sources"][0]["computed_facts"]
    assert facts["status"] == "available" and facts["tie"]
    assert facts["closest_sources"] == ["Apple Health", "Google Health"]
    assert facts["does_not_establish_device_accuracy"]
    assert [d["value"] for d in facts["distances"]] == ["10", "10"]
