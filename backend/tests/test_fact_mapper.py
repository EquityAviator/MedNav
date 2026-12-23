"""Deterministic FHIR fact mapper (roadmap P0, L1)."""

from __future__ import annotations

import pytest

from app.fhir.facts import resource_fact
from app.tools.fhir_resource import get_patient_fhir_resource
from app.verifier.claims import verify_claims


def test_observation_keeps_value_unit_date_code_status():
    fact = resource_fact({
        "resourceType": "Observation", "id": "o1", "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4"}], "text": "Hemoglobin A1c"},
        "effectiveDateTime": "2026-10-01T09:00:00Z",
        "valueQuantity": {"value": 7.1, "unit": "%"},
        "interpretation": [{"text": "High"}],
        "referenceRange": [{"low": {"value": 4, "unit": "%"}, "high": {"value": 5.6, "unit": "%"}}],
    })
    assert fact == (
        "Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; interpretation High; "
        "reference range 4 % to 5.6 %; status final."
    )


def test_observation_components_blood_pressure():
    fact = resource_fact({
        "resourceType": "Observation", "id": "bp", "status": "final",
        "code": {"text": "Blood pressure panel"},
        "effectiveDateTime": "2026-09-01",
        "component": [
            {"code": {"text": "Systolic"}, "valueQuantity": {"value": 132, "unit": "mmHg"}},
            {"code": {"text": "Diastolic"}, "valueQuantity": {"value": 84, "unit": "mmHg"}},
        ],
    })
    assert "Systolic 132 mmHg; Diastolic 84 mmHg" in fact
    assert "2026-09-01" in fact


def test_observation_without_value_falls_back_to_model():
    assert resource_fact({"resourceType": "Observation", "id": "x", "code": {"text": "Note"}}) is None


def test_condition_status_and_dates():
    fact = resource_fact({
        "resourceType": "Condition", "id": "c1",
        "code": {"coding": [{"system": "http://snomed.info/sct", "code": "44054006", "display": "Diabetes mellitus type 2"}]},
        "clinicalStatus": {"coding": [{"code": "active"}]},
        "verificationStatus": {"coding": [{"code": "confirmed"}]},
        "onsetDateTime": "2019-03-04",
    })
    assert fact == (
        "Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; "
        "verification confirmed; onset 2019-03-04."
    )


def test_medication_request_with_dosage():
    fact = resource_fact({
        "resourceType": "MedicationRequest", "id": "m1", "status": "active", "intent": "order",
        "medicationCodeableConcept": {"coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "860975", "display": "Metformin 500 MG"}]},
        "authoredOn": "2026-01-10",
        "dosageInstruction": [{"text": "1 tablet twice daily"}],
    })
    assert "Metformin 500 MG (RxNorm 860975)" in fact
    assert "status active" in fact and "authored 2026-01-10" in fact and "1 tablet twice daily" in fact


def test_allergy_encounter_immunization_patient():
    assert "criticality high" in resource_fact({
        "resourceType": "AllergyIntolerance", "id": "a", "code": {"text": "Penicillin"}, "criticality": "high",
        "reaction": [{"manifestation": [{"text": "Hives"}]}],
    })
    enc = resource_fact({
        "resourceType": "Encounter", "id": "e", "status": "finished", "class": {"code": "AMB"},
        "type": [{"text": "Office visit"}], "period": {"start": "2026-11-02T10:00:00Z", "end": "2026-11-02T10:30:00Z"},
    })
    assert enc == "Encounter Office visit; class AMB; from 2026-11-02 to 2026-11-02; status finished."
    assert "given 2025-10-01" in resource_fact({
        "resourceType": "Immunization", "id": "i", "status": "completed",
        "vaccineCode": {"text": "Influenza"}, "occurrenceDateTime": "2025-10-01",
    })
    assert "born 1985-06-15" in resource_fact({
        "resourceType": "Patient", "id": "p", "name": [{"given": ["Ada"], "family": "Lovelace"}],
        "birthDate": "1985-06-15",
    })


def test_narrative_and_unknown_types_go_to_model():
    assert resource_fact({"resourceType": "DocumentReference", "id": "d"}) is None
    assert resource_fact({"resourceType": "CarePlan", "id": "cp"}) is None
    assert resource_fact({"resourceType": "Condition", "id": "c"}) is None  # no code to read
    assert resource_fact("not a resource") is None  # type: ignore[arg-type]


def test_malformed_resource_does_not_crash():
    assert resource_fact({"resourceType": "Encounter", "id": "e", "type": "oops", "period": 5}) is None


def test_mapped_fact_supports_natural_claim_wording():
    fact = resource_fact({
        "resourceType": "Observation", "id": "o1", "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4"}], "text": "Hemoglobin A1c"},
        "effectiveDateTime": "2026-10-01T09:00:00Z", "valueQuantity": {"value": 7.0, "unit": "%"},
    })
    result = verify_claims(
        [{"text": "Hemoglobin A1c was 7.0% on 2026-10-01.", "fact_ids": ["fact-1"]}],
        [{"fact": fact}],
    )
    assert result.verified and not result.rejected


# --- truncation disclosure (I-13) --------------------------------------------



class _PagedFHIR:
    def __init__(self, bundle):
        self.bundle = bundle
        self.params = None

    async def search_bundle(self, resource_type, *, params=None, count=None):
        self.params = params
        return self.bundle


def _obs(i):
    return {"resourceType": "Observation", "id": f"o{i}", "status": "final", "code": {"text": "A1c"},
            "effectiveDateTime": "2026-10-01", "valueQuantity": {"value": 7, "unit": "%"}}


@pytest.mark.asyncio
async def test_capped_page_with_next_link_is_disclosed():
    bundle = {"resourceType": "Bundle", "entry": [{"resource": _obs(i)} for i in range(20)],
              "link": [{"relation": "self", "url": "x"}, {"relation": "next", "url": "y"}]}
    fhir = _PagedFHIR(bundle)
    result = await get_patient_fhir_resource(fhir, "pat-004", "Observation")
    assert fhir.params["_total"] == "accurate"
    assert result["truncated"] is True
    assert "older ones exist" in result["note"]


@pytest.mark.asyncio
async def test_accurate_total_gives_n_of_m_note():
    bundle = {"resourceType": "Bundle", "total": 57, "entry": [{"resource": _obs(i)} for i in range(20)]}
    result = await get_patient_fhir_resource(_PagedFHIR(bundle), "pat-004", "Observation")
    assert result["note"] == "Showing the 20 most recent of 57 Observation resources."


@pytest.mark.asyncio
async def test_complete_page_has_no_note():
    bundle = {"resourceType": "Bundle", "total": 3, "entry": [{"resource": _obs(i)} for i in range(3)]}
    result = await get_patient_fhir_resource(_PagedFHIR(bundle), "pat-004", "Observation")
    assert result["truncated"] is False and result["note"] is None
