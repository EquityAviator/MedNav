"""Tests for health/config API endpoints (P0-5)."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.config.service import SettingsService
from app.main import create_app
from tests.helpers import make_completion, structured_tool_message

FHIR_BASE = "http://127.0.0.1:8080/fhir"
LLM_URL = "http://127.0.0.1:1234/v1/chat/completions"

CAPABILITY = {
    "resourceType": "CapabilityStatement",
    "fhirVersion": "4.0.1",
    "software": {"name": "HAPI FHIR Server"},
}


@pytest.fixture
def app(tmp_path):
    service = SettingsService(path=tmp_path / "settings.json")
    return create_app(service)


async def _client(app) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_get_config_and_presets(app):
    async with await _client(app) as client:
        config = await client.get("/api/config")
        presets = await client.get("/api/config/presets")

    assert config.status_code == 200
    body = config.json()
    assert body["llm"]["base_url"] == ""
    assert body["llm"]["api_key_set"] is False
    assert body["fhir_base_url"] == FHIR_BASE
    assert body["show_external_endpoint_banner"] is False

    assert presets.status_code == 200
    ids = [p["id"] for p in presets.json()["presets"]]
    assert ids == ["lm_studio", "ollama", "vllm", "unsloth", "llama_cpp", "openai", "custom"]
    vllm = next(p for p in presets.json()["presets"] if p["id"] == "vllm")
    assert vllm["base_url"] == "http://127.0.0.1:8001/v1"


@pytest.mark.asyncio
async def test_put_config_updates_and_blocks_external_without_override(app):
    async with await _client(app) as client:
        blocked = await client.put(
            "/api/config",
            json={"llm": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"}},
        )
        assert blocked.status_code == 400
        assert "external" in blocked.json()["detail"].lower()

        saved = await client.put(
            "/api/config",
            json={
                "llm": {
                    "base_url": "http://127.0.0.1:1234/v1",
                    "model": "medgemma-2-e4b",
                    "api_key": "secret",
                    "temperature": 0.2,
                }
            },
        )
        assert saved.status_code == 200
        body = saved.json()
        assert body["llm"]["base_url"] == "http://127.0.0.1:1234/v1"
        assert body["llm"]["api_key_set"] is True
        assert "api_key" not in body["llm"]

        enabled = await client.put("/api/config", json={"allow_external_endpoints": True})
        assert enabled.status_code == 200
        assert enabled.json()["show_external_endpoint_banner"] is True

        allowed = await client.put(
            "/api/config",
            json={"llm": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"}},
        )
        assert allowed.status_code == 200
        assert allowed.json()["llm"]["base_url"] == "https://api.openai.com/v1"


@pytest.mark.asyncio
async def test_cors_locked_to_frontend_origin(app):
    async with await _client(app) as client:
        allowed = await client.get("/api/config", headers={"Origin": "http://127.0.0.1:3000"})
        other = await client.get("/api/config", headers={"Origin": "http://evil.example.com"})

    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
    assert other.headers.get("access-control-allow-origin") is None


@pytest.mark.asyncio
async def test_health_endpoint_ok_and_degraded(app):
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{FHIR_BASE}/metadata").mock(return_value=httpx.Response(200, json=CAPABILITY))
        async with await _client(app) as client:
            ok = await client.get("/api/health")

    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "ok"
    assert body["service"] == "mednav-backend"
    assert body["fhir"]["reachable"] is True
    assert body["fhir"]["fhir_version"] == "4.0.1"

    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{FHIR_BASE}/metadata").mock(side_effect=httpx.ConnectError("refused"))
        async with await _client(app) as client:
            degraded = await client.get("/api/health")

    assert degraded.status_code == 200
    body = degraded.json()
    assert body["status"] == "degraded"
    assert body["fhir"]["reachable"] is False

    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{FHIR_BASE}/metadata").mock(return_value=httpx.Response(403, text="auth required"))
        async with await _client(app) as client:
            forbidden = await client.get("/api/health")

    assert forbidden.status_code == 200
    body = forbidden.json()
    assert body["status"] == "degraded"
    assert body["fhir"]["reachable"] is True
    assert body["fhir"]["status"] == "error"


@pytest.mark.asyncio
async def test_test_fhir_endpoint(app):
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{FHIR_BASE}/metadata").mock(return_value=httpx.Response(200, json=CAPABILITY))
        async with await _client(app) as client:
            response = await client.post("/api/config/test-fhir", json={})
    assert response.status_code == 200
    assert response.json()["reachable"] is True

    async with await _client(app) as client:
        blocked = await client.post(
            "/api/config/test-fhir", json={"fhir_base_url": "https://hapi.fhir.org/baseR4"}
        )
    assert blocked.status_code == 400


@pytest.mark.asyncio
async def test_test_llm_endpoint(app):
    async with await _client(app) as client:
        unconfigured = await client.post("/api/config/test-llm")
        assert unconfigured.status_code == 400

        await client.put(
            "/api/config",
            json={"llm": {"base_url": "http://127.0.0.1:1234/v1", "model": "medgemma-2-e4b"}},
        )

    responses = [
        httpx.Response(200, json=make_completion({"content": "ok"})),
        httpx.Response(200, json=make_completion(structured_tool_message("echo", {"value": "test"}))),
        httpx.Response(200, json=make_completion({"content": '{"ok": true}'})),
    ]
    with respx.mock(assert_all_called=True) as mock:
        mock.post(LLM_URL).mock(side_effect=responses)
        async with await _client(app) as client:
            report = await client.post("/api/config/test-llm")

    assert report.status_code == 200
    body = report.json()
    assert body["api_reachable"] is True
    assert body["tools_supported_structured"] is True
    assert body["json_schema_supported"] is True
    assert body["backend"] == "lm_studio"
    assert body["supported"] is True
