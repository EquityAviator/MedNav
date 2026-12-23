"""Tests for the startup capability probe (Architecture §4.3.3)."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.llm.capability_probe import run_capability_probe
from app.llm.client import ConfigurableLLMClient, LLMConfig
from tests.helpers import make_completion, structured_tool_message

BASE = "http://127.0.0.1:1234/v1"
URL = f"{BASE}/chat/completions"


def _client() -> ConfigurableLLMClient:
    return ConfigurableLLMClient(LLMConfig(base_url=BASE, model="medgemma-2-e4b"))


@pytest.mark.asyncio
async def test_probe_all_capabilities_supported():
    responses = [
        httpx.Response(200, json=make_completion({"content": "ok"})),
        httpx.Response(
            200,
            json=make_completion(structured_tool_message("echo", {"value": "test"})),
        ),
        httpx.Response(200, json=make_completion({"content": '{"ok": true}'})),
    ]
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(side_effect=responses)
        client = _client()
        try:
            report = await run_capability_probe(client)
        finally:
            await client.aclose()

    assert len(route.calls) == 3
    assert report.api_reachable is True
    assert report.tools_supported_structured is True
    assert report.tools_supported_text_fallback is False
    assert report.json_schema_supported is True
    assert report.supported is True
    assert report.backend == "lm_studio"
    assert report.errors == []


@pytest.mark.asyncio
async def test_probe_text_fallback_only_is_supported():
    responses = [
        httpx.Response(200, json=make_completion({"content": "ok"})),
        httpx.Response(
            200,
            json=make_completion(
                {"content": '{"name": "echo", "arguments": {"value": "test"}}'}
            ),
        ),
        httpx.Response(200, json=make_completion({"content": '{"ok": true}'})),
    ]
    with respx.mock(assert_all_called=True) as mock:
        mock.post(URL).mock(side_effect=responses)
        client = _client()
        try:
            report = await run_capability_probe(client)
        finally:
            await client.aclose()

    assert report.api_reachable is True
    assert report.tools_supported_structured is False
    assert report.tools_supported_text_fallback is True
    assert report.tool_calling_supported is True
    assert report.supported is True


@pytest.mark.asyncio
async def test_probe_unreachable_reports_not_reachable():
    with respx.mock(assert_all_called=True) as mock:
        mock.post(URL).mock(side_effect=httpx.ConnectError("refused"))
        client = _client()
        try:
            report = await run_capability_probe(client)
        finally:
            await client.aclose()

    assert report.api_reachable is False
    assert report.tools_supported_structured is False
    assert report.tools_supported_text_fallback is False
    assert report.json_schema_supported is False
    assert report.supported is False
    assert any("reachability" in e for e in report.errors)


@pytest.mark.asyncio
async def test_probe_json_schema_rejected_is_not_fatal():
    responses = [
        httpx.Response(200, json=make_completion({"content": "ok"})),
        httpx.Response(
            200,
            json=make_completion(structured_tool_message("echo", {"value": "test"})),
        ),
        httpx.Response(400, json={"error": {"message": "response_format unsupported"}}),
    ]
    with respx.mock(assert_all_called=True) as mock:
        mock.post(URL).mock(side_effect=responses)
        client = _client()
        try:
            report = await run_capability_probe(client)
        finally:
            await client.aclose()

    assert report.api_reachable is True
    assert report.tools_supported_structured is True
    assert report.json_schema_supported is False
    assert report.supported is True
    assert any("json_schema" in e for e in report.errors)
