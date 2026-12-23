"""Tests for /api/query and /api/query/stream (P1-9)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from app.config.service import SettingsService
from app.main import create_app
from tests.helpers import make_completion

FHIR_BASE = "http://127.0.0.1:8080/fhir"
LLM_URL = "http://127.0.0.1:1234/v1/chat/completions"

PATIENT = {
    "resourceType": "Patient",
    "id": "pat-001",
    "identifier": [{"value": "MRN-1001", "type": {"coding": [{"code": "MR"}]}}],
    "name": [{"given": ["Ada"], "family": "Lovelace"}],
    "gender": "female",
    "birthDate": "1985-06-15",
}
OBS = {
    "resourceType": "Observation",
    "id": "obs-1",
    "status": "final",
    "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4"}], "text": "Hemoglobin A1c"},
    "effectiveDateTime": "2026-10-01T09:00:00Z",
    "valueQuantity": {"value": 7.1, "unit": "%"},
}


def _bundle(resources):
    return {
        "resourceType": "Bundle",
        "type": "searchset",
        "total": len(resources),
        "entry": [{"resource": r} for r in resources],
    }


@pytest.fixture
def app(tmp_path):
    return create_app(SettingsService(path=tmp_path / "settings.json"))


async def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def _llm_responses():
    plan = {"plan": [{"resource_type": "Observation", "filter_code": None, "rationale": "labs"}]}
    claims = {"claims": [{"text": "Hemoglobin A1c was 7.1% on 2026-10-01.", "fact_ids": ["fact-1"]}]}
    return [
        # LM Studio fast path: plain-chat JSON with reasoning off (planner, then synthesis).
        httpx.Response(200, json=make_completion({"content": json.dumps(plan)})),
        httpx.Response(200, json=make_completion({"content": json.dumps(claims)})),
    ]


def _mock_routes(mock):
    mock.get(f"{FHIR_BASE}/Patient/pat-001/$everything").mock(
        return_value=httpx.Response(200, json=_bundle([PATIENT, OBS]))
    )
    mock.get(f"{FHIR_BASE}/Observation").mock(
        return_value=httpx.Response(200, json=_bundle([OBS]))
    )
    mock.post(LLM_URL).mock(side_effect=_llm_responses())


@pytest.mark.asyncio
async def test_query_unconfigured_returns_400(app):
    async with await _client(app) as client:
        response = await client.post("/api/query", json={"patient_id": "pat-001", "question": "Give an overview of the labs."})
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_query_non_stream_returns_grounded_result(app):
    async with await _client(app) as client:
        saved = await client.put(
            "/api/config",
            json={"llm": {"base_url": "http://127.0.0.1:1234/v1", "model": "medgemma-2-e4b-it"}},
        )
        assert saved.status_code == 200
        with respx.mock(assert_all_called=True) as mock:
            _mock_routes(mock)
            response = await client.post(
                "/api/query", json={"patient_id": "pat-001", "question": "Give an overview of the HbA1c results."}
            )

    assert response.status_code == 200
    body = response.json()
    assert body["answer_state"] == "grounded"
    assert "7.1%" in body["final_answer"]
    assert body["sources"] == [
        {"resource_type": "Observation", "resource_id": "obs-1", "label": "Observation/obs-1"}
    ]
    assert body["backend"] == "lm_studio"


@pytest.mark.asyncio
async def test_query_stream_emits_events_then_result(app):
    async with await _client(app) as client:
        await client.put(
            "/api/config",
            json={"llm": {"base_url": "http://127.0.0.1:1234/v1", "model": "medgemma-2-e4b-it"}},
        )
        with respx.mock(assert_all_called=True) as mock:
            _mock_routes(mock)
            async with client.stream(
                "POST",
                "/api/query/stream",
                json={"patient_id": "pat-001", "question": "Give an overview of the HbA1c results."},
            ) as response:
                assert response.status_code == 200
                assert response.headers["content-type"].startswith("text/event-stream")
                text = "".join([chunk async for chunk in response.aiter_text()])

    payloads = [
        json.loads(line[len("data: "):])
        for line in text.splitlines()
        if line.startswith("data: ")
    ]
    assert len(payloads) >= 4
    assert payloads[-1]["type"] == "result"
    assert payloads[-1]["answer_state"] == "grounded"
    assert "7.1%" in payloads[-1]["final_answer"]
    assert payloads[-1]["sources"]

    steps = {p.get("step") for p in payloads if p.get("type") != "result"}
    assert {"manifest", "identify_resources", "retrieve_resource", "summarize_facts", "final_synthesis"} <= steps
    for payload in payloads:
        assert payload.get("backend") == "lm_studio"
        assert payload.get("event_id")
        assert payload.get("timestamp")


def test_evidence_lists_cited_records_first_and_is_capped():
    from app.api.routes.query import MAX_SOURCES, _evidence_sources

    facts = [{"source_type": "Condition", "source_id": f"c{i}", "fact": "x"} for i in range(60)]
    sources = [{"resource_type": "Condition", "resource_id": f"c{i}", "label": f"Condition/c{i}"} for i in range(60)]
    out = _evidence_sources({"retrieved_facts": facts, "sources": sources, "claims": [{"text": "t", "fact_ids": ["fact-60"]}]})
    assert out[0]["resource_id"] == "c59"
    assert len(out) == MAX_SOURCES
