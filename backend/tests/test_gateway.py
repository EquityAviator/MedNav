"""Model gateway: budget, deadline, per-call timeout, circuit breaker."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.agent import gateway
from app.agent.gateway import GuardedLLM, LLMBudgetError, LLMCircuitOpenError, RunBudget
from app.llm.errors import LLMConnectionError, LLMHTTPError, LLMTimeoutError


class StubLLM:
    def __init__(self, behaviour="ok", delay=0.0):
        self.config = SimpleNamespace(base_url="http://127.0.0.1:1234/v1", model="m")
        self.behaviour = behaviour
        self.delay = delay
        self.calls = 0
        self.marker = "forwarded"

    async def chat_with_tool_call(self, *args, **kwargs):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.behaviour == "down":
            raise LLMConnectionError("refused")
        if self.behaviour == "500":
            raise LLMHTTPError(500, "boom")
        if self.behaviour == "400":
            raise LLMHTTPError(400, "bad")
        return "ok"


@pytest.mark.asyncio
async def test_forwards_attributes_and_calls():
    inner = StubLLM()
    llm = GuardedLLM(inner)
    assert llm.marker == "forwarded" and llm.config is inner.config
    assert await llm.chat_with_tool_call([], []) == "ok"
    assert llm.budget.calls == 1


@pytest.mark.asyncio
async def test_call_budget_is_enforced():
    llm = GuardedLLM(StubLLM(), RunBudget(max_calls=2))
    await llm.chat_with_tool_call([], [])
    await llm.chat_with_tool_call([], [])
    with pytest.raises(LLMBudgetError):
        await llm.chat_with_tool_call([], [])


@pytest.mark.asyncio
async def test_hung_call_is_cut_off():
    llm = GuardedLLM(StubLLM(delay=0.5), RunBudget(call_timeout_s=0.05))
    with pytest.raises(LLMTimeoutError):
        await llm.chat_with_tool_call([], [])


@pytest.mark.asyncio
async def test_deadline_stops_new_calls():
    llm = GuardedLLM(StubLLM(), RunBudget(deadline_s=0.5))
    with pytest.raises(LLMBudgetError):
        await llm.chat_with_tool_call([], [])


@pytest.mark.asyncio
async def test_breaker_opens_after_outages_and_fails_fast():
    inner = StubLLM("down")
    for _ in range(gateway.BREAKER_THRESHOLD):
        with pytest.raises(LLMConnectionError):
            await GuardedLLM(inner).chat_with_tool_call([], [])
    calls_before = inner.calls
    with pytest.raises(LLMCircuitOpenError):
        await GuardedLLM(inner).chat_with_tool_call([], [])
    assert inner.calls == calls_before  # the server was not called again


@pytest.mark.asyncio
async def test_server_errors_trip_breaker_but_client_errors_do_not():
    bad_request = StubLLM("400")
    for _ in range(gateway.BREAKER_THRESHOLD + 1):
        with pytest.raises(LLMHTTPError):
            await GuardedLLM(bad_request).chat_with_tool_call([], [])
    gateway.reset_breakers()
    server = StubLLM("500")
    for _ in range(gateway.BREAKER_THRESHOLD):
        with pytest.raises(LLMHTTPError):
            await GuardedLLM(server).chat_with_tool_call([], [])
    with pytest.raises(LLMCircuitOpenError):
        await GuardedLLM(server).chat_with_tool_call([], [])


@pytest.mark.asyncio
async def test_breaker_half_opens_after_cooldown(monkeypatch):
    inner = StubLLM("down")
    for _ in range(gateway.BREAKER_THRESHOLD):
        with pytest.raises(LLMConnectionError):
            await GuardedLLM(inner).chat_with_tool_call([], [])
    monkeypatch.setattr(gateway, "BREAKER_COOLDOWN_S", 0.0)
    inner.behaviour = "ok"
    assert await GuardedLLM(inner).chat_with_tool_call([], []) == "ok"
