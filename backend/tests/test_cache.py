"""Tests for SQLite LLM response cache (P4-5)."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.cache.sqlite_cache import SQLiteLLMCache
from app.llm.client import ConfigurableLLMClient, LLMConfig
from tests.helpers import make_completion

URL = "http://127.0.0.1:1234/v1/chat/completions"


def test_cache_roundtrip_and_ttl(tmp_path):
    cache = SQLiteLLMCache(tmp_path / "cache.sqlite")
    payload = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    assert cache.get("m", payload) is None

    cache.set("m", payload, {"id": "abc", "choices": []})
    assert cache.get("m", payload) == {"id": "abc", "choices": []}

    # Model and payload both form part of the key.
    assert cache.get("other", payload) is None
    assert cache.get("m", {**payload, "temperature": 0.2}) is None

    # ttl=0 expires immediately; ttl=-1 disables expiry.
    assert SQLiteLLMCache(tmp_path / "cache.sqlite", ttl_seconds=0).get("m", payload) is None
    assert SQLiteLLMCache(tmp_path / "cache.sqlite", ttl_seconds=-1).get("m", payload) == {
        "id": "abc",
        "choices": [],
    }

    assert cache.clear() == 1
    assert cache.get("m", payload) is None


@pytest.mark.asyncio
async def test_client_uses_cache_for_identical_requests(tmp_path):
    cache = SQLiteLLMCache(tmp_path / "cache.sqlite")
    cfg = LLMConfig(base_url="http://127.0.0.1:1234/v1", model="medgemma-2-e4b-it")
    body = make_completion({"content": '{"answer": "cached"}'})

    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(return_value=httpx.Response(200, json=body))
        client = ConfigurableLLMClient(cfg, cache=cache)
        try:
            first = await client.chat([{"role": "user", "content": "Say hi"}], temperature=0.0)
            second = await client.chat([{"role": "user", "content": "Say hi"}], temperature=0.0)
            third = await client.chat([{"role": "user", "content": "Say hello"}], temperature=0.0)
        finally:
            await client.aclose()

    assert len(route.calls) == 2  # third prompt is different -> real HTTP call
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert third.cache_hit is False
    assert second.content == '{"answer": "cached"}'


@pytest.mark.asyncio
@pytest.mark.parametrize("temperature,content", [
    (0.3, '{"answer": "sampled"}'),   # retry-style sampled call: never replayed
    (0.0, "Sorry, I cannot help."),   # unusable prose: never replayed
])
async def test_client_does_not_cache_sampled_or_unusable_replies(tmp_path, temperature, content):
    cache = SQLiteLLMCache(tmp_path / "cache.sqlite")
    cfg = LLMConfig(base_url="http://127.0.0.1:1234/v1", model="medgemma-2-e4b-it")
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(return_value=httpx.Response(200, json=make_completion({"content": content})))
        client = ConfigurableLLMClient(cfg, cache=cache)
        try:
            await client.chat([{"role": "user", "content": "q"}], temperature=temperature)
            again = await client.chat([{"role": "user", "content": "q"}], temperature=temperature)
        finally:
            await client.aclose()
    assert len(route.calls) == 2
    assert again.cache_hit is False


@pytest.mark.asyncio
async def test_cache_key_includes_server(tmp_path):
    cache = SQLiteLLMCache(tmp_path / "cache.sqlite")
    body = make_completion({"content": '{"answer": 1}'})
    with respx.mock(assert_all_called=True) as mock:
        a = mock.post(URL).mock(return_value=httpx.Response(200, json=body))
        b = mock.post("http://127.0.0.1:11434/v1/chat/completions").mock(return_value=httpx.Response(200, json=body))
        for base in ("http://127.0.0.1:1234/v1", "http://127.0.0.1:11434/v1"):
            client = ConfigurableLLMClient(LLMConfig(base_url=base, model="m"), cache=cache)
            try:
                await client.chat([{"role": "user", "content": "q"}], temperature=0.0)
            finally:
                await client.aclose()
    assert len(a.calls) == 1 and len(b.calls) == 1
