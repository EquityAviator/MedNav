"""The claim checker against the attack sets: false claims blocked, true claims kept."""

from __future__ import annotations

import pytest

from app.verifier.claims import verify_claims
from tests.checker_cases import load_cases


@pytest.mark.parametrize("case", load_cases(), ids=lambda c: f"{'true' if c['ok'] else 'false'}: {c['text'][:70]}")
def test_attack_set(case):
    out = verify_claims([{"text": case["text"], "fact_ids": case["fact_ids"]}], case["facts"], case["derived"])
    assert bool(out.verified) == case["ok"], out.rejected


def test_a_cited_fact_repeated_word_for_word_is_supported():
    fact = {"fact": "Zzyzx panel was weird on 2026-01-01.", "source_id": "z", "source_type": "Observation"}
    assert verify_claims([{"text": fact["fact"], "fact_ids": ["fact-1"]}], [fact]).verified


def test_record_id_is_accepted_as_a_citation():
    facts = load_cases()[0]["facts"]
    out = verify_claims([{"text": "Glucose was 96 mg/dL.", "fact_ids": ["Observation/glu"]}], facts)
    assert out.verified[0]["fact_ids"] == ["fact-4"]


def test_digits_inside_a_date_do_not_support_a_value():
    fact = {"fact": "Hemoglobin A1c was 7.1 % on 2026-10-01; status final.", "source_type": "Observation"}
    out = verify_claims([{"text": "Hemoglobin A1c was 10 %.", "fact_ids": ["fact-1"]}], [fact])
    assert out.rejected[0]["reasons"] == ["unsupported number: 10"]


def test_record_ids_in_the_text_are_bound_to_their_values():
    facts = load_cases()[0]["facts"]
    facts = [{**f, "source_id": f"obs-{f['source_id']}-1"} for f in facts]  # ids that contain "a1c"
    def ok(text):
        return bool(verify_claims([{"text": text, "fact_ids": ["fact-2", "fact-3"]}], facts).verified)
    assert ok("Hemoglobin A1c was 7.1 % (obs-a1c-new-1) and 8 % (obs-a1c-old-1).")
    assert not ok("Hemoglobin A1c was 8 % (obs-a1c-new-1) and 7.1 % (obs-a1c-old-1).")
