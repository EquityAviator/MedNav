"""Shared test fixtures."""

from __future__ import annotations

import pytest

from app.agent.gateway import reset_breakers


@pytest.fixture(autouse=True)
def _closed_breakers():
    """The model-server circuit breaker is process-wide; isolate every test."""
    reset_breakers()
    yield
    reset_breakers()


@pytest.fixture(autouse=True)
def _no_llm_cache(monkeypatch):
    """Tests must never read or write the real on-disk LLM cache."""
    monkeypatch.setenv("LLM_CACHE_ENABLED", "0")
