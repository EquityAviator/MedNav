"""Tests for ConfigurableLLMClient (P0-2, Architecture §4.3)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from app.llm.client import (
    ConfigurableLLMClient,
    LLMConfig,
    is_loopback_url,
    resolve_backend,
)
from app.llm.errors import (
    ExternalEndpointBlockedError,
    LLMConfigError,
    LLMConnectionError,
    LLMHTTPError,
)
from tests.helpers import make_completion, structured_tool_message

BASE = "http://127.0.0.1:1234/v1"
URL = f"{BASE}/chat/completions"

MANIFEST_TOOL = {
    "type": "function",
    "function": {
        "name": "get_patient_data_manifest",
        "description": "Return available resource types for a patient.",
        "parameters": {
            "type": "object",
            "properties": {
                "patient_id": {"type": "string", "description": "FHIR patient id"},
                "note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            },
            "required": ["patient_id"],
        },
    },
}


def _config(**overrides) -> LLMConfig:
    values = {"base_url": BASE, "model": "medgemma-2-e4b", "api_key": "test-key"}
    values.update(overrides)
    return LLMConfig(**values)


def test_config_validation_and_privacy_guard():
    with pytest.raises(LLMConfigError):
        LLMConfig(base_url="", model="m").validate()
    with pytest.raises(LLMConfigError):
        LLMConfig(base_url=BASE, model="").validate()
    with pytest.raises(LLMConfigError):
        LLMConfig(base_url="ftp://127.0.0.1/v1", model="m").validate()

    external = LLMConfig(base_url="https://api.openai.com/v1", model="gpt-4o-mini")
    with pytest.raises(ExternalEndpointBlockedError):
        ConfigurableLLMClient(external)
    allowed = ConfigurableLLMClient(
        LLMConfig(
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            allow_external_endpoints=True,
        )
    )
    assert allowed.backend == "cloud"


def test_loopback_detection_and_backend_labels():
    assert is_loopback_url("http://localhost:1234/v1")
    assert is_loopback_url("http://127.0.0.1:8000/v1")
    assert is_loopback_url("http://[::1]:1234/v1")
    assert not is_loopback_url("http://10.0.0.5:1234/v1")
    assert not is_loopback_url("http://localhost.evil.com/v1")
    assert not is_loopback_url("file:///tmp/x")

    assert resolve_backend("http://localhost:1234/v1") == "lm_studio"
    assert resolve_backend("http://127.0.0.1:11434/v1") == "ollama"
    assert resolve_backend("http://127.0.0.1:8001/v1") == "vllm"
    assert resolve_backend("http://127.0.0.1:8080/v1") == "custom"
    assert resolve_backend("https://api.openai.com/v1") == "cloud"
    assert resolve_backend("https://my-proxy.example.com/v1") == "custom"


@pytest.mark.asyncio
async def test_structured_tool_call_normalizes_schema_and_sends_auth():
    body = make_completion(structured_tool_message("get_patient_data_manifest", {"patient_id": "p1"}))
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(return_value=httpx.Response(200, json=body))
        client = ConfigurableLLMClient(_config())
        try:
            result = await client.chat_with_tool_call(
                [{"role": "user", "content": "Summarize this patient's record."}],
                [MANIFEST_TOOL],
            )
        finally:
            await client.aclose()

    assert result.tool_call is not None
    assert result.tool_call.name == "get_patient_data_manifest"
    assert result.tool_call.arguments == {"patient_id": "p1"}
    assert result.tool_call_source == "structured"
    assert result.attempts == 1
    assert result.parse_errors == []
    assert result.backend == "lm_studio"
    assert result.backend_model == "medgemma-2-e4b"
    assert result.usage["total_tokens"] == 18
    assert result.normalized_tools is not None

    request = route.calls[0].request
    assert request.headers["authorization"] == "Bearer test-key"
    payload = json.loads(request.content)
    assert payload["model"] == "medgemma-2-e4b"
    assert payload["tool_choice"] == "auto"
    sent_tool = payload["tools"][0]["function"]
    assert "anyOf" not in sent_tool["parameters"]["properties"]["note"]
    assert sent_tool["parameters"]["properties"]["note"]["type"] == "string"
    assert sent_tool["parameters"]["required"] == ["patient_id"]
    assert result.normalized_tools[0] == payload["tools"][0]


@pytest.mark.asyncio
async def test_text_fallback_tool_call_no_retry():
    content = '{"name": "get_patient_data_manifest", "arguments": {"patient_id": "p2"}}'
    body = make_completion({"content": content})
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(return_value=httpx.Response(200, json=body))
        client = ConfigurableLLMClient(_config())
        try:
            result = await client.chat_with_tool_call(
                [{"role": "user", "content": "What data exists?"}], [MANIFEST_TOOL]
            )
        finally:
            await client.aclose()

    assert len(route.calls) == 1
    assert result.tool_call_source == "text_fallback"
    assert result.tool_call is not None
    assert result.tool_call.arguments == {"patient_id": "p2"}
    assert result.attempts == 1
    assert result.parse_errors == []


@pytest.mark.asyncio
async def test_unparseable_retries_once_with_narrowed_instruction():
    first = make_completion({"content": "I think I should look at the patient's chart."})
    second = make_completion(structured_tool_message("get_patient_data_manifest", {"patient_id": "p3"}))
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(side_effect=[httpx.Response(200, json=first), httpx.Response(200, json=second)])
        client = ConfigurableLLMClient(_config())
        try:
            result = await client.chat_with_tool_call(
                [{"role": "user", "content": "What data exists?"}], [MANIFEST_TOOL]
            )
        finally:
            await client.aclose()

    assert len(route.calls) == 2
    second_payload = json.loads(route.calls[1].request.content)
    system_msgs = [m for m in second_payload["messages"] if m["role"] == "system"]
    assert len(system_msgs) == 1
    assert "Return only a tool call" in system_msgs[0]["content"]
    assert "get_patient_data_manifest" in system_msgs[0]["content"]
    assert result.tool_call is not None
    assert result.tool_call.arguments == {"patient_id": "p3"}
    assert result.attempts == 2
    assert len(result.parse_errors) == 1
    assert "attempt 1" in result.parse_errors[0]


@pytest.mark.asyncio
async def test_unparseable_twice_records_both_attempts():
    first = make_completion({"content": "no call here"})
    second = make_completion({"content": "still just prose"})
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(side_effect=[httpx.Response(200, json=first), httpx.Response(200, json=second)])
        client = ConfigurableLLMClient(_config())
        try:
            result = await client.chat_with_tool_call(
                [{"role": "user", "content": "What data exists?"}], [MANIFEST_TOOL]
            )
        finally:
            await client.aclose()

    assert len(route.calls) == 2
    assert result.tool_call is None
    assert result.tool_call_source == "unparseable"
    assert result.attempts == 2
    assert len(result.parse_errors) == 2
    assert "attempt 1" in result.parse_errors[0]
    assert "attempt 2" in result.parse_errors[1]


@pytest.mark.asyncio
async def test_plain_chat_without_tools():
    body = make_completion({"content": "ok"})
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(return_value=httpx.Response(200, json=body))
        client = ConfigurableLLMClient(_config(api_key=None))
        try:
            result = await client.chat([{"role": "user", "content": "Say ok"}])
        finally:
            await client.aclose()

    assert result.content == "ok"
    assert result.tool_call_source == "none"
    assert "tools" not in json.loads(route.calls[0].request.content)
    assert "authorization" not in route.calls[0].request.headers


@pytest.mark.asyncio
async def test_chat_json_requests_normalized_schema_and_parses_content():
    body = make_completion({"content": '{"plan": [{"resource_type": "Observation"}]}'})
    schema = {
        "type": "object",
        "properties": {
            "plan": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"resource_type": {"anyOf": [{"type": "string"}, {"type": "null"}]}},
                    "required": ["resource_type"],
                },
            }
        },
        "required": ["plan"],
    }
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(return_value=httpx.Response(200, json=body))
        client = ConfigurableLLMClient(_config())
        try:
            result = await client.chat_json(
                [{"role": "user", "content": "Plan"}], schema, name="plan"
            )
        finally:
            await client.aclose()

    payload = json.loads(route.calls[0].request.content)
    rf = payload["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["name"] == "plan"
    item_props = rf["json_schema"]["schema"]["properties"]["plan"]["items"]["properties"]
    assert "anyOf" not in item_props["resource_type"]
    assert item_props["resource_type"]["type"] == "string"
    assert result.structured_data == {"plan": [{"resource_type": "Observation"}]}
    assert result.parse_errors == []


@pytest.mark.asyncio
async def test_http_and_connection_errors():
    with respx.mock(assert_all_called=True) as mock:
        mock.post(URL).mock(return_value=httpx.Response(500, text="boom"))
        client = ConfigurableLLMClient(_config())
        try:
            with pytest.raises(LLMHTTPError) as excinfo:
                await client.chat([{"role": "user", "content": "hi"}])
        finally:
            await client.aclose()
    assert excinfo.value.status_code == 500

    with respx.mock(assert_all_called=True) as mock:
        mock.post(URL).mock(side_effect=httpx.ConnectError("connection refused"))
        client = ConfigurableLLMClient(_config())
        try:
            with pytest.raises(LLMConnectionError):
                await client.chat([{"role": "user", "content": "hi"}])
        finally:
            await client.aclose()
