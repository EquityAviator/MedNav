"""Tests for the deterministic claims verifier (FR-3.2)."""

from __future__ import annotations

from app.verifier.claims import (
    format_raw_facts,
    format_verified_answer,
    resolve_fact_id,
    strip_inline_fact_markers,
    verify_claims,
)

FACTS = [
    {
        "fact": "Hemoglobin A1c was 7.1% on 2026-10-01.",
        "source_id": "obs-1",
        "source_type": "Observation",
        "provenance": "record",
        "truncated": False,
    },
    {
        "fact": "Patient is taking metformin 500 mg.",
        "source_id": "med-1",
        "source_type": "MedicationRequest",
        "provenance": "record",
        "truncated": False,
    },
]


def test_resolve_fact_id_forms():
    assert resolve_fact_id("fact-1", 2) == 0
    assert resolve_fact_id("FACT-2", 2) == 1
    assert resolve_fact_id("2", 2) == 1
    assert resolve_fact_id("fact-3", 2) is None
    assert resolve_fact_id("bogus", 2) is None
    assert resolve_fact_id(None, 2) is None


def test_supported_claim_passes():
    result = verify_claims(
        [{"text": "Hemoglobin A1c was 7.1% on 2026-10-01.", "fact_ids": ["fact-1"]}], FACTS
    )
    assert result.pre_verifier_count == 1
    assert result.post_verifier_count == 1
    assert result.rejected == []
    assert result.verified[0]["fact_ids"] == ["fact-1"]


def test_unsupported_number_date_unit_are_rejected():
    result = verify_claims(
        [
            {"text": "Hemoglobin A1c was 9.9% on 2026-10-01.", "fact_ids": ["fact-1"]},
            {"text": "Hemoglobin A1c was 7.1% on 2025-01-01.", "fact_ids": ["fact-1"]},
            {"text": "Hemoglobin A1c was 7.1 mg/dL.", "fact_ids": ["fact-1"]},
        ],
        FACTS,
    )
    assert result.verified == []
    assert len(result.rejected) == 3
    reasons = [r["reasons"] for r in result.rejected]
    assert any("unsupported number: 9.9" in r for r in reasons)
    assert any("unsupported date: 2025-01-01" in r for r in reasons)
    assert any("unsupported unit: mg/dl" in r for r in reasons)


def test_unresolvable_fact_ids_and_empty_claims_rejected():
    result = verify_claims(
        [
            {"text": "Patient has diabetes.", "fact_ids": ["fact-99"]},
            {"text": "Patient has diabetes.", "fact_ids": []},
            {"text": "", "fact_ids": ["fact-1"]},
            "not a dict",
        ],
        FACTS,
    )
    assert result.verified == []
    assert len(result.rejected) == 3
    assert result.pre_verifier_count == 3


def test_cited_fact_must_support_the_claim():
    # Metformin 500 mg is in fact-2, not fact-1
    result = verify_claims(
        [{"text": "Patient takes metformin 500 mg.", "fact_ids": ["fact-1"]}], FACTS
    )
    assert result.verified == []
    assert any("unsupported number: 500" in r for r in result.rejected[0]["reasons"])

    ok = verify_claims(
        [{"text": "Patient takes metformin 500 mg.", "fact_ids": ["fact-2"]}], FACTS
    )
    assert ok.post_verifier_count == 1


def test_inline_fact_markers_are_stripped_before_verification_and_display():
    assert strip_inline_fact_markers("The latest HbA1c value was 7.1% (fact-1).") == (
        "The latest HbA1c value was 7.1%."
    )
    assert strip_inline_fact_markers("Recorded on 2026-10-01 [fact-2]") == "Recorded on 2026-10-01"
    assert strip_inline_fact_markers("Per fact-1, the value is 7.1%.") == "Per, the value is 7.1%."

    result = verify_claims(
        [
            {"text": "The latest HbA1c value was 7.1% (fact-1).", "fact_ids": ["fact-1"]},
            {"text": "It was recorded on 2026-10-01 (fact-1).", "fact_ids": ["fact-1"]},
        ],
        FACTS,
    )
    assert result.rejected == []
    assert result.post_verifier_count == 2
    assert result.verified[0]["text"] == "The latest HbA1c value was 7.1%."
    assert result.verified[1]["text"] == "It was recorded on 2026-10-01."


def test_multiple_claims_mixed_keeps_only_verified():
    result = verify_claims(
        [
            {"text": "Hemoglobin A1c was 7.1% on 2026-10-01.", "fact_ids": ["fact-1"]},
            {"text": "Hemoglobin A1c was 12.5%.", "fact_ids": ["fact-1"]},
        ],
        FACTS,
    )
    assert result.pre_verifier_count == 2
    assert result.post_verifier_count == 1
    assert len(result.rejected) == 1


def test_format_helpers():
    answer = format_verified_answer(
        [{"text": "Hemoglobin A1c was 7.1% on 2026-10-01."}],
        truncation_notes=["Showing the 20 most recent of 143 Observation resources."],
    )
    assert "7.1%" in answer
    assert "Note: Showing the 20 most recent of 143 Observation resources." in answer

    raw = format_raw_facts(FACTS)
    assert "- Hemoglobin A1c was 7.1% on 2026-10-01. (Observation/obs-1)" in raw
    assert "MedicationRequest/med-1" in raw
