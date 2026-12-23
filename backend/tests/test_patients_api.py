"""Tests for patient context mapping + /api/patients endpoints (Priority 2)."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.config.service import SettingsService
from app.fhir.context import build_patient_context
from app.main import create_app

FHIR_BASE = "http://127.0.0.1:8080/fhir"

PATIENT = {
    "resourceType": "Patient",
    "id": "pat-001",
    "identifier": [{"value": "MRN-1001", "type": {"coding": [{"code": "MR"}]}}],
    "name": [{"given": ["Ada"], "family": "Lovelace"}],
    "gender": "female",
    "birthDate": "1985-06-15",
}
CONDITION = {
    "resourceType": "Condition",
    "id": "cond-1",
    "code": {"coding": [{"code": "44054006", "display": "Diabetes mellitus type 2"}], "text": "Type 2 diabetes mellitus"},
}
MED = {
    "resourceType": "MedicationRequest",
    "id": "med-1",
    "medicationCodeableConcept": {"text": "Metformin 500 mg oral tablet"},
}
ALLERGY = {
    "resourceType": "AllergyIntolerance",
    "id": "alg-1",
    "code": {"text": "Penicillin"},
    "reaction": [{"manifestation": [{"text": "Rash"}]}],
}
ENCOUNTER = {
    "resourceType": "Encounter",
    "id": "enc-1",
    "status": "finished",
    "class": {"code": "AMB", "display": "Ambulatory"},
    "type": [{"text": "Endocrinology"}],
    "period": {"start": "2026-11-28T10:00:00Z"},
    "reasonCode": [{"text": "A1c review"}],
}
OBS = {
    "resourceType": "Observation",
    "id": "obs-1",
    "status": "final",
    "code": {"coding": [{"code": "4548-4"}], "text": "HbA1c"},
    "effectiveDateTime": "2026-10-01T09:00:00Z",
    "valueQuantity": {"value": 7.1, "unit": "%"},
}
OBS_OLD = {
    "resourceType": "Observation",
    "id": "obs-0",
    "status": "final",
    "code": {"coding": [{"code": "4548-4"}], "text": "HbA1c"},
    "effectiveDateTime": "2026-04-01T09:00:00Z",
    "valueQuantity": {"value": 8.0, "unit": "%"},
}


def test_build_patient_context_maps_resources():
    ctx = build_patient_context([PATIENT, CONDITION, MED, ALLERGY, ENCOUNTER, OBS, OBS_OLD])
    assert ctx["id"] == "pat-001"
    assert ctx["mrn"] == "MRN-1001"
    assert ctx["name"] == "Ada Lovelace"
    assert ctx["sex"] == "Female"
    assert ctx["conditions"] == ["Type 2 diabetes mellitus"]
    assert ctx["medications"] == ["Metformin 500 mg oral tablet"]
    assert ctx["allergies"] == ["Penicillin (Rash)"]
    assert ctx["lastEncounters"][0]["type"] == "Endocrinology"
    assert ctx["lastEncounters"][0]["date"] == "2026-11-28"
    assert ctx["lastEncounters"][0]["note"] == "A1c review"
    # latest observation first, deduped by label
    assert ctx["vitals"] == [{"label": "HbA1c", "value": "7.1 %"}]
    assert ctx["resource_types"]["Observation"] == 2


@pytest.fixture
def app(tmp_path):
    return create_app(SettingsService(path=tmp_path / "settings.json"))


async def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def _bundle(resources):
    return {"resourceType": "Bundle", "type": "searchset", "total": len(resources), "entry": [{"resource": r} for r in resources]}


@pytest.mark.asyncio
async def test_list_patients_endpoint(app):
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{FHIR_BASE}/Patient").mock(return_value=httpx.Response(200, json=_bundle([PATIENT])))
        async with await _client(app) as client:
            response = await client.get("/api/patients?limit=5")
    assert response.status_code == 200
    patients = response.json()["patients"]
    assert len(patients) == 1
    assert patients[0]["id"] == "pat-001"
    assert patients[0]["name"] == "Ada Lovelace"
    assert patients[0]["mrn"] == "MRN-1001"


@pytest.mark.asyncio
async def test_patient_context_endpoint(app):
    everything = _bundle([PATIENT, CONDITION, MED, ALLERGY, OBS])
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{FHIR_BASE}/Patient/pat-001/$everything").mock(
            return_value=httpx.Response(200, json=everything)
        )
        async with await _client(app) as client:
            response = await client.get("/api/patients/pat-001/context")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Ada Lovelace"
    assert body["conditions"] == ["Type 2 diabetes mellitus"]
    assert body["vitals"][0]["label"] == "HbA1c"


@pytest.mark.asyncio
async def test_patient_context_not_found_and_fhir_down(app):
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{FHIR_BASE}/Patient/missing/$everything").mock(
            return_value=httpx.Response(404, json={"resourceType": "OperationOutcome"})
        )
        async with await _client(app) as client:
            not_found = await client.get("/api/patients/missing/context")
    assert not_found.status_code == 404

    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{FHIR_BASE}/Patient/pat-001/$everything").mock(side_effect=httpx.ConnectError("refused"))
        async with await _client(app) as client:
            down = await client.get("/api/patients/pat-001/context")
    assert down.status_code == 503
