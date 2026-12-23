"""Tests for the local settings service (P0-4)."""

from __future__ import annotations

import json

import pytest

from app.config.defaults import FHIR_BASE_URL_DEFAULT
from app.config.models import LLMSettingsUpdate, SettingsUpdate
from app.config.net_guard import ExternalEndpointBlockedError
from app.config.service import SettingsService
from app.llm.errors import LLMConfigError


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
        "LLM_BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
        "LLM_TEMPERATURE",
        "LLM_MAX_TOKENS",
        "FHIR_BASE_URL",
        "ALLOW_EXTERNAL_ENDPOINTS",
        "MEDNAV_SETTINGS_FILE",
    ):
        monkeypatch.delenv(name, raising=False)


def _service(tmp_path) -> SettingsService:
    return SettingsService(path=tmp_path / "settings.json")


def test_defaults_when_no_file(tmp_path):
    service = _service(tmp_path)
    settings = service.get_settings()
    assert settings.llm.base_url == ""
    assert settings.llm.model == ""
    assert settings.llm.temperature == 0.4
    assert settings.llm.max_tokens == 2048
    assert settings.fhir_base_url == FHIR_BASE_URL_DEFAULT
    assert settings.allow_external_endpoints is False

    public = service.public_settings()
    assert public["llm"]["api_key_set"] is False
    assert "api_key" not in public["llm"]
    assert public["show_external_endpoint_banner"] is False
    assert len(public["presets"]) == 7


def test_update_persists_and_masks_api_key(tmp_path):
    path = tmp_path / "settings.json"
    service = SettingsService(path=path)
    updated = service.update_settings(
        SettingsUpdate(
            llm=LLMSettingsUpdate(
                base_url="http://127.0.0.1:1234/v1",
                model="medgemma-2-e4b",
                api_key="secret-key",
                temperature=0.2,
                max_tokens=1024,
            )
        )
    )
    assert updated.llm.base_url == "http://127.0.0.1:1234/v1"
    assert path.exists()

    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["llm"]["api_key"] == "secret-key"

    public = service.public_settings()
    assert public["llm"]["api_key_set"] is True
    assert "secret-key" not in json.dumps(public)

    reloaded = SettingsService(path=path)
    assert reloaded.get_settings().llm.model == "medgemma-2-e4b"
    assert reloaded.get_settings().llm.api_key == "secret-key"


def test_api_key_kept_when_omitted_and_cleared_when_empty(tmp_path):
    service = _service(tmp_path)
    service.update_settings(SettingsUpdate(llm=LLMSettingsUpdate(api_key="secret")))
    service.update_settings(SettingsUpdate(llm=LLMSettingsUpdate(model="medgemma-2-e4b")))
    assert service.get_settings().llm.api_key == "secret"

    service.update_settings(SettingsUpdate(llm=LLMSettingsUpdate(api_key="")))
    assert service.get_settings().llm.api_key == ""
    assert service.public_settings()["llm"]["api_key_set"] is False


def test_external_endpoint_override_and_banner(tmp_path):
    service = _service(tmp_path)
    with pytest.raises(Exception) as excinfo:
        service.update_settings(
            SettingsUpdate(llm=LLMSettingsUpdate(base_url="https://api.openai.com/v1", model="gpt-4o-mini"))
        )
    assert "external" in str(excinfo.value).lower()

    settings = service.update_settings(SettingsUpdate(allow_external_endpoints=True))
    assert settings.allow_external_endpoints is True
    assert service.public_settings()["show_external_endpoint_banner"] is True

    service.update_settings(
        SettingsUpdate(llm=LLMSettingsUpdate(base_url="https://api.openai.com/v1", model="gpt-4o-mini"))
    )
    assert service.get_settings().llm.base_url == "https://api.openai.com/v1"

    # FHIR external endpoint is also blocked without the override
    with pytest.raises(ExternalEndpointBlockedError):
        service.update_settings(
            SettingsUpdate(fhir_base_url="https://hapi.fhir.org/baseR4", allow_external_endpoints=False)
        )


def test_invalid_values_rejected(tmp_path):
    service = _service(tmp_path)
    with pytest.raises(ValueError):
        service.update_settings(SettingsUpdate(llm=LLMSettingsUpdate(base_url="ftp://127.0.0.1/v1")))
    with pytest.raises(ValueError):
        service.update_settings(SettingsUpdate(llm=LLMSettingsUpdate(temperature=3.0)))
    with pytest.raises(ValueError):
        service.update_settings(SettingsUpdate(llm=LLMSettingsUpdate(max_tokens=0)))
    with pytest.raises(ValueError):
        service.update_settings(SettingsUpdate(fhir_base_url="not-a-url"))


def test_preview_does_not_persist(tmp_path):
    service = _service(tmp_path)
    preview = service.preview_settings(
        SettingsUpdate(llm=LLMSettingsUpdate(base_url="http://127.0.0.1:11434/v1", model="medgemma2:e4b"))
    )
    assert preview.llm.base_url == "http://127.0.0.1:11434/v1"
    assert service.get_settings().llm.base_url == ""
    assert not (tmp_path / "settings.json").exists()


def test_client_configs(tmp_path):
    service = _service(tmp_path)
    with pytest.raises(LLMConfigError):
        service.to_llm_config()

    service.update_settings(
        SettingsUpdate(
            llm=LLMSettingsUpdate(
                base_url="http://127.0.0.1:11434/v1", model="medgemma2:e4b", api_key="k"
            )
        )
    )
    llm_config = service.to_llm_config()
    assert llm_config.base_url == "http://127.0.0.1:11434/v1"
    assert llm_config.model == "medgemma2:e4b"
    assert llm_config.api_key == "k"

    fhir_config = service.to_fhir_config()
    assert fhir_config.base_url == FHIR_BASE_URL_DEFAULT
    assert fhir_config.allow_external_endpoints is False
