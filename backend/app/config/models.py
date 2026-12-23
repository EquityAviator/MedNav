"""Settings models and provider presets (P0-4, UI/UX Settings Modal)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.config.defaults import FHIR_BASE_URL_DEFAULT


class LLMSettings(BaseModel):
    """Configurable OpenAI-compatible LLM endpoint."""

    base_url: str = ""
    api_key: str = ""
    model: str = ""
    temperature: float = 0.4
    max_tokens: int = 2048


class Settings(BaseModel):
    """Persisted local settings."""

    llm: LLMSettings = Field(default_factory=LLMSettings)
    fhir_base_url: str = FHIR_BASE_URL_DEFAULT
    allow_external_endpoints: bool = False


class LLMSettingsUpdate(BaseModel):
    """Partial update for the LLM settings block."""

    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None


class SettingsUpdate(BaseModel):
    """Partial update for the full settings object."""

    llm: LLMSettingsUpdate | None = None
    fhir_base_url: str | None = None
    allow_external_endpoints: bool | None = None


class FHIRTestRequest(BaseModel):
    """Optional unsaved FHIR base URL for connection testing."""

    fhir_base_url: str | None = None


# Provider presets from UI/UX doc §Settings Modal, with fixed ports from
# Architecture §4.6 (vLLM 8001, llama.cpp 8081 — no collision with backend/HAPI).
PROVIDER_PRESETS: list[dict[str, object]] = [
    {
        "id": "lm_studio",
        "label": "LM Studio",
        "base_url": "http://127.0.0.1:1234/v1",
        "requires_api_key": False,
        "example_model": "medgemma-2-e4b",
    },
    {
        "id": "ollama",
        "label": "Ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "requires_api_key": False,
        "example_model": "medgemma2:e4b",
    },
    {
        "id": "vllm",
        "label": "vLLM",
        "base_url": "http://127.0.0.1:8001/v1",
        "requires_api_key": False,
        "example_model": "google/medgemma-2-e4b",
    },
    {
        "id": "unsloth",
        "label": "Unsloth",
        "base_url": "http://127.0.0.1:8888/v1",
        "requires_api_key": False,
        "example_model": "unsloth/medgemma-2-e4b",
    },
    {
        "id": "llama_cpp",
        "label": "llama.cpp server",
        "base_url": "http://127.0.0.1:8081/v1",
        "requires_api_key": False,
        "example_model": "medgemma-2-e4b",
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "requires_api_key": True,
        "example_model": "gpt-4o-mini",
    },
    {
        "id": "custom",
        "label": "Custom",
        "base_url": "",
        "requires_api_key": False,
        "example_model": "",
    },
]
