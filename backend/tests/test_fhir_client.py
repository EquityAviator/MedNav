"""Tests for the local FHIR client (P0-3)."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
import respx

from app.fhir.client import FHIRClient, FHIRConfig, bundle_resources
from app.fhir.errors import (
    ExternalEndpointBlockedError,
    FHIRConfigError,
    FHIRConnectionError,
    FHIRHTTPError,
    FHIRNotFoundError,
    FHIRResponseError,
)
from app.fhir.mappers import patient_age, patient_display_name, patient_mrn, summarize_patient

BASE = "http://127.0.0.1:8080/fhir"

PATIENT = {
    "resourceType": "Patient",
    "id": "pat-1",
    "identifier": [
        {"system": "http://example.org/mrn", "value": "MRN-1001", "type": {"coding": [{"code": "MR"}]}}
    ],
    "name": [{"given": ["Ada"], "family": "Lovelace"}],
    "gender": "female",
    "birthDate": "1985-06-15",
}


def _bundle(resources: list[dict]) -> dict:
    return {
        "resourceType": "Bundle",
        "type": "searchset",
        "total": len(resources),
        "entry": [{"resource": r} for r in resources],
    }


def test_config_validation_and_privacy_guard():
    with pytest.raises(FHIRConfigError):
        FHIRConfig(base_url="").validate()
    with pytest.raises(FHIRConfigError):
        FHIRConfig(base_url="ftp://127.0.0.1/fhir").validate()

    external = FHIRConfig(base_url="https://hapi.fhir.org/baseR4")
    with pytest.raises(ExternalEndpointBlockedError):
        FHIRClient(external)
    allowed = FHIRClient(FHIRConfig(base_url="https://hapi.fhir.org/baseR4", allow_external_endpoints=True))
    assert allowed.config.base_url.startswith("https://")


@pytest.mark.asyncio
async def test_list_patients_sends_expected_query_params():
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(f"{BASE}/Patient").mock(
            return_value=httpx.Response(200, json=_bundle([PATIENT]))
        )
        client = FHIRClient()
        try:
            patients = await client.list_patients(limit=5)
        finally:
            await client.aclose()

    assert len(patients) == 1
    assert patients[0]["id"] == "pat-1"
    request = route.calls[0].request
    assert request.url.params["_count"] == "5"
    assert "_sort" not in request.url.params
    assert "application/fhir+json" in request.headers["accept"]


@pytest.mark.asyncio
async def test_list_patients_empty_bundle_returns_empty_list():
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{BASE}/Patient").mock(
            return_value=httpx.Response(200, json={"resourceType": "Bundle", "type": "searchset", "total": 0})
        )
        client = FHIRClient()
        try:
            patients = await client.list_patients()
        finally:
            await client.aclose()
    assert patients == []


@pytest.mark.asyncio
async def test_get_patient_and_not_found():
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{BASE}/Patient/pat-1").mock(return_value=httpx.Response(200, json=PATIENT))
        client = FHIRClient()
        try:
            patient = await client.get_patient("pat-1")
        finally:
            await client.aclose()
    assert patient["id"] == "pat-1"

    outcome = {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": "error", "diagnostics": "Resource not found"}],
    }
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{BASE}/Patient/missing").mock(return_value=httpx.Response(404, json=outcome))
        client = FHIRClient()
        try:
            with pytest.raises(FHIRNotFoundError) as excinfo:
                await client.get_patient("missing")
        finally:
            await client.aclose()
    assert excinfo.value.status_code == 404
    assert excinfo.value.outcome_message == "Resource not found"


@pytest.mark.asyncio
async def test_search_resources_and_get_resource():
    obs = {"resourceType": "Observation", "id": "obs-1", "status": "final"}
    with respx.mock(assert_all_called=True) as mock:
        search_route = mock.get(f"{BASE}/Observation").mock(
            return_value=httpx.Response(200, json=_bundle([obs]))
        )
        read_route = mock.get(f"{BASE}/Observation/obs-1").mock(
            return_value=httpx.Response(200, json=obs)
        )
        client = FHIRClient()
        try:
            results = await client.search_resources(
                "Observation", params={"patient": "pat-1", "code": "http://loinc.org|4548-4"}, count=10
            )
            single = await client.get_resource("Observation", "obs-1")
        finally:
            await client.aclose()

    assert results[0]["id"] == "obs-1"
    assert single["id"] == "obs-1"
    params = search_route.calls[0].request.url.params
    assert params["patient"] == "pat-1"
    assert params["_count"] == "10"
    assert params["code"] == "http://loinc.org|4548-4"
    assert read_route.calls[0].request.url.path == "/fhir/Observation/obs-1"


@pytest.mark.asyncio
async def test_invalid_resource_type_is_rejected_before_http():
    client = FHIRClient()
    try:
        with pytest.raises(ValueError):
            await client.search_resources("../Patient")
        with pytest.raises(ValueError):
            await client.get_resource("patient", "1")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_http_error_and_connection_error():
    outcome = {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": "error", "details": {"text": "Invalid search parameter"}}],
    }
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{BASE}/Condition").mock(return_value=httpx.Response(400, json=outcome))
        client = FHIRClient()
        try:
            with pytest.raises(FHIRHTTPError) as excinfo:
                await client.search_resources("Condition")
        finally:
            await client.aclose()
    assert excinfo.value.status_code == 400
    assert excinfo.value.outcome_message == "Invalid search parameter"

    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{BASE}/Patient").mock(side_effect=httpx.ConnectError("refused"))
        client = FHIRClient()
        try:
            with pytest.raises(FHIRConnectionError):
                await client.list_patients()
        finally:
            await client.aclose()


@pytest.mark.asyncio
async def test_health_check_ok_and_unreachable():
    capability = {
        "resourceType": "CapabilityStatement",
        "fhirVersion": "4.0.1",
        "software": {"name": "HAPI FHIR Server"},
    }
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{BASE}/metadata").mock(return_value=httpx.Response(200, json=capability))
        client = FHIRClient()
        try:
            health = await client.check_health()
        finally:
            await client.aclose()
    assert health.reachable is True
    assert health.status == "ok"
    assert health.fhir_version == "4.0.1"
    assert health.software == "HAPI FHIR Server"

    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{BASE}/metadata").mock(side_effect=httpx.ConnectError("refused"))
        client = FHIRClient()
        try:
            health = await client.check_health()
        finally:
            await client.aclose()
    assert health.reachable is False
    assert health.status == "unreachable"
    assert health.error


def test_bundle_resources_and_patient_mappers():
    assert bundle_resources({"resourceType": "Bundle"}) == []
    assert bundle_resources(_bundle([PATIENT]))[0]["id"] == "pat-1"

    assert patient_display_name(PATIENT) == "Ada Lovelace"
    assert patient_mrn(PATIENT) == "MRN-1001"
    assert patient_age("1985-06-15", on_date=date(2026, 6, 14)) == 40
    assert patient_age("1985-06-15", on_date=date(2026, 6, 15)) == 41
    assert patient_age("not-a-date") is None
    summary = summarize_patient(PATIENT)
    assert summary["id"] == "pat-1"
    assert summary["name"] == "Ada Lovelace"
    assert summary["mrn"] == "MRN-1001"
    assert summary["age"] is not None


def _page(resources, next_url=None):
    links = [{"relation": "next", "url": next_url}] if next_url else []
    return httpx.Response(200, json={"resourceType": "Bundle", "link": links,
                                     "entry": [{"resource": r} for r in resources]})


@pytest.mark.asyncio
async def test_long_record_is_read_in_full_not_just_the_first_page():
    """Regression: only page 1 was read, so later record types looked absent ("no allergies")."""
    patient = {"resourceType": "Patient", "id": "p"}
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{BASE}/Patient/p/$everything").mock(
            return_value=_page([patient], f"{BASE}?_getpages=x&_getpagesoffset=1"))
        mock.get(f"{BASE}/Patient/p").mock(return_value=httpx.Response(200, json=patient))
        mock.get(f"{BASE}/Observation").mock(
            return_value=_page([{"resourceType": "Observation", "id": "o1"}], f"{BASE}?_getpages=y"))
        mock.get(f"{BASE}/", params={"_getpages": "y"}).mock(
            return_value=_page([{"resourceType": "Observation", "id": "o2"}]))
        mock.get(f"{BASE}/AllergyIntolerance").mock(
            return_value=_page([{"resourceType": "AllergyIntolerance", "id": "a1"}]))
        mock.route(url__startswith=BASE).mock(return_value=_page([]))
        client = FHIRClient()
        try:
            resources = await client.get_patient_everything("p")
        finally:
            await client.aclose()
    assert [r["id"] for r in resources] == ["p", "o1", "o2", "a1"]


@pytest.mark.asyncio
async def test_next_page_link_to_another_server_is_refused():
    with respx.mock() as mock:
        mock.get(f"{BASE}/Patient/p/$everything").mock(return_value=_page([], "http://evil.example/fhir?_getpages=x"))
        client = FHIRClient()
        try:
            with pytest.raises(FHIRResponseError):
                await client.get_patient_everything("p")
        finally:
            await client.aclose()
