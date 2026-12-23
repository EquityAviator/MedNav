"""Tests for tool layer: manifest, FHIR resource retrieval, registry (P1-1, P1-2)."""

from __future__ import annotations

import pytest

from app.tools.context_budget import estimate_tokens
from app.tools.fhir_resource import get_patient_fhir_resource
from app.tools.manifest import build_manifest, get_patient_data_manifest, manifest_tool_spec
from app.tools.registry import ToolRegistry, ToolSpec

PATIENT = {
    "resourceType": "Patient",
    "id": "pat-001",
    "identifier": [{"value": "MRN-1001", "type": {"coding": [{"code": "MR"}]}}],
    "name": [{"given": ["Ada"], "family": "Lovelace"}],
    "gender": "female",
    "birthDate": "1985-06-15",
}


def _obs(index: int, code: str = "4548-4", date: str | None = None) -> dict:
    return {
        "resourceType": "Observation",
        "id": f"obs-{index}",
        "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": code}], "text": "Hemoglobin A1c"},
        "subject": {"reference": "Patient/pat-001"},
        "effectiveDateTime": date or f"2026-10-{(index % 28) + 1:02d}T09:00:00Z",
        "valueQuantity": {"value": 7.0 + (index % 10) / 10, "unit": "%"},
        "note": [{"text": "n" * 120}],
    }


class FakeFHIR:
    def __init__(self, everything=None, bundle=None, error=None):
        self.everything = everything or []
        self.bundle = bundle or {"resourceType": "Bundle", "type": "searchset", "total": 0, "entry": []}
        self.error = error
        self.search_calls = []
        self.everything_calls = []

    async def get_patient_everything(self, patient_id, resource_types=None):
        self.everything_calls.append(patient_id)
        if self.error:
            raise self.error
        return self.everything

    async def search_bundle(self, resource_type, *, params=None, count=None):
        self.search_calls.append((resource_type, params, count))
        if self.error:
            raise self.error
        return self.bundle


def test_build_manifest_counts_types_and_codes():
    resources = [
        PATIENT,
        _obs(1, "4548-4"),
        _obs(2, "4548-4"),
        _obs(3, "2339-0"),
        {
            "resourceType": "Condition",
            "id": "cond-1",
            "code": {"coding": [{"code": "44054006"}], "text": "Type 2 diabetes"},
        },
        {
            "resourceType": "MedicationRequest",
            "id": "med-1",
            "medicationCodeableConcept": {"coding": [{"code": "860975"}]},
        },
    ]
    manifest = build_manifest(resources, "pat-001")
    assert manifest["patient_id"] == "pat-001"
    assert manifest["demographics"]["name"] == "Ada Lovelace"
    assert manifest["resource_types"] == {
        "Patient": 1,
        "Observation": 3,
        "Condition": 1,
        "MedicationRequest": 1,
    }
    assert manifest["total_resources"] == 6
    assert manifest["codes"]["Observation"] == ["4548-4", "2339-0"]
    assert manifest["codes"]["Condition"] == ["44054006"]
    assert manifest["codes"]["MedicationRequest"] == ["860975"]


@pytest.mark.asyncio
async def test_manifest_tool_fetches_everything():
    fhir = FakeFHIR(everything=[PATIENT, _obs(1)])
    manifest = await get_patient_data_manifest(fhir, "pat-001")
    assert fhir.everything_calls == ["pat-001"]
    assert manifest["resource_types"]["Observation"] == 1


@pytest.mark.asyncio
async def test_resource_tool_requests_sorted_bounded_and_cleans():
    entries = [{"resource": _obs(i)} for i in range(5)]
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 42, "entry": entries}
    fhir = FakeFHIR(bundle=bundle)
    result = await get_patient_fhir_resource(
        fhir, "pat-001", "Observation", "4548-4", max_tokens=3000
    )
    resource_type, params, _ = fhir.search_calls[0]
    assert resource_type == "Observation"
    assert params["patient"] == "pat-001"
    assert params["_sort"] == "-date"
    assert params["_count"] == "200"  # one named test: code reads its whole history
    assert params["code"] == "4548-4"

    assert result["truncated"] is True
    assert result["total_available"] == 42
    assert result["shown_count"] == 5
    assert result["estimated_tokens"] <= 3000
    assert "Showing the 5 most recent of 42 Observation resources." in result["note"]
    assert result["raw_ids"] == [f"obs-{i}" for i in range(5)]
    assert all("meta" not in r and "text" not in r for r in result["resources"])


@pytest.mark.asyncio
async def test_resource_tool_trims_large_bundle_under_ceiling():
    entries = [{"resource": _obs(i)} for i in range(60)]
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 143, "entry": entries}
    fhir = FakeFHIR(bundle=bundle)
    result = await get_patient_fhir_resource(fhir, "pat-001", "Observation")
    assert fhir.search_calls[0][1]["_count"] == "20"  # mixed tests: newest page only
    assert result["truncated"] is True
    assert result["estimated_tokens"] <= 3000
    assert estimate_tokens(result["resources"]) <= 3000
    assert 0 < result["shown_count"] < 60
    assert result["resources"][0]["id"] == "obs-0"
    assert "most recent of 143" in result["note"]


@pytest.mark.asyncio
async def test_resource_tool_uses_recorded_date_sort_for_condition():
    cond = {
        "resourceType": "Condition",
        "id": "cond-1",
        "code": {"coding": [{"code": "44054006"}], "text": "Type 2 diabetes"},
    }
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 1, "entry": [{"resource": cond}]}
    fhir = FakeFHIR(bundle=bundle)
    result = await get_patient_fhir_resource(fhir, "pat-001", "Condition")
    _, params, _ = fhir.search_calls[0]
    assert params["_sort"] == "-recorded-date"
    assert result["shown_count"] == 1


@pytest.mark.asyncio
async def test_resource_tool_omits_sort_for_patient():
    patient = {"resourceType": "Patient", "id": "pat-001", "name": [{"text": "Ada Lovelace"}]}
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 1, "entry": [{"resource": patient}]}
    fhir = FakeFHIR(bundle=bundle)
    result = await get_patient_fhir_resource(fhir, "pat-001", "Patient")
    _, params, _ = fhir.search_calls[0]
    assert "_sort" not in params
    assert "_id" in params
    assert "patient" not in params
    assert result["shown_count"] == 1


@pytest.mark.asyncio
async def test_resource_tool_not_truncated_when_complete():
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 2, "entry": [{"resource": _obs(0)}, {"resource": _obs(1)}]}
    fhir = FakeFHIR(bundle=bundle)
    result = await get_patient_fhir_resource(fhir, "pat-001", "Observation")
    assert result["truncated"] is False
    assert result["note"] is None
    assert result["shown_count"] == 2


@pytest.mark.asyncio
async def test_registry_registers_and_executes_tools():
    fhir = FakeFHIR(everything=[PATIENT, _obs(1)])
    registry = ToolRegistry()
    registry.register(manifest_tool_spec(fhir))
    assert registry.names() == ["get_patient_data_manifest"]
    schema = registry.schemas()[0]
    assert schema["type"] == "function"
    assert schema["function"]["parameters"]["required"] == ["patient_id"]

    result = await registry.execute("get_patient_data_manifest", {"patient_id": "pat-001"})
    assert result["resource_types"]["Observation"] == 1

    with pytest.raises(ValueError):
        registry.register(manifest_tool_spec(fhir))
    with pytest.raises(KeyError):
        await registry.execute("unknown_tool", {})

    async def handler(args):
        return {"ok": True}

    spec = ToolSpec(name="ping", description="Ping", parameters={"type": "object", "properties": {}}, handler=handler)
    registry.register(spec)
    assert await registry.execute("ping", {}) == {"ok": True}


def test_manifest_names_every_code_for_the_planner():
    """Regression: the planner saw bare codes, 25 at most, and guessed the first one."""
    many = [{"resourceType": "Observation", "id": f"o{i}",
             "code": {"coding": [{"code": f"{i}-1", "display": f"Test {i}"}]}} for i in range(60)]
    vaccine = {"resourceType": "Immunization", "id": "v1", "vaccineCode": {"coding": [{"code": "187"}], "text": "zoster"}}
    manifest = build_manifest([*many, vaccine], "p")
    assert manifest["code_names"]["Observation"]["59-1"] == "Test 59"
    assert manifest["code_names"]["Immunization"] == {"187": "zoster"}


@pytest.mark.asyncio
async def test_immunization_filter_uses_its_own_search_parameter():
    fhir = FakeFHIR(bundle={"resourceType": "Bundle", "entry": []})
    await get_patient_fhir_resource(fhir, "p", "Immunization", "187")
    params = fhir.search_calls[-1][1]
    assert params["vaccine-code"] == "187"
    assert "code" not in params
