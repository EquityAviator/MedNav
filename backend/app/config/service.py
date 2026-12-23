"""Local settings service (P0-4, Architecture §4.3, §5, §6.1).

- Reads/writes LLM endpoint settings and the FHIR base URL to a local JSON file.
- Never logs API keys in plain text.
- Enforces loopback-only endpoints unless ``allow_external_endpoints`` is
  explicitly enabled; the public view exposes a banner flag when it is.
- Environment variables (optionally from repo-root ``.env``) seed defaults when
  no settings file exists; the persisted file takes precedence afterwards.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.config.defaults import FHIR_BASE_URL_DEFAULT
from app.config.models import (
    PROVIDER_PRESETS,
    LLMSettings,
    Settings,
    SettingsUpdate,
)
from app.config.net_guard import ensure_endpoint_allowed
from app.fhir.client import FHIRConfig
from app.llm.client import LLMConfig
from app.llm.errors import LLMConfigError

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SETTINGS_PATH = _REPO_ROOT / "data" / "settings.json"

try:  # optional convenience: load repo-root .env when python-dotenv is installed
    from dotenv import load_dotenv

    load_dotenv(_REPO_ROOT / ".env", override=False)
except (ImportError, OSError):  # pragma: no cover - dotenv is optional
    pass


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def settings_from_env() -> Settings:
    """Build default settings from environment variables (no server hardcoded)."""
    try:
        temperature = float(os.getenv("LLM_TEMPERATURE", "0.4"))
    except ValueError:
        temperature = 0.4
    try:
        max_tokens = int(os.getenv("LLM_MAX_TOKENS", "2048"))
    except ValueError:
        max_tokens = 2048
    return Settings(
        llm=LLMSettings(
            base_url=os.getenv("LLM_BASE_URL", "").strip(),
            api_key=os.getenv("LLM_API_KEY", ""),
            model=os.getenv("LLM_MODEL", "").strip(),
            temperature=temperature,
            max_tokens=max_tokens,
        ),
        fhir_base_url=os.getenv("FHIR_BASE_URL", FHIR_BASE_URL_DEFAULT).strip(),
        allow_external_endpoints=_env_bool("ALLOW_EXTERNAL_ENDPOINTS", False),
    )


def _validate_http_url(value: str, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} is required")
    if urlparse(value).scheme not in ("http", "https"):
        raise ValueError(f"{label} must start with http:// or https://")


def validate_settings(settings: Settings) -> None:
    """Validate settings and enforce the loopback-only privacy policy."""
    llm = settings.llm
    if llm.base_url:
        _validate_http_url(llm.base_url, "LLM base URL")
        ensure_endpoint_allowed(
            llm.base_url,
            allow_external=settings.allow_external_endpoints,
            label="LLM endpoint",
        )
    if not (0.0 <= float(llm.temperature) <= 2.0):
        raise ValueError("temperature must be between 0.0 and 2.0")
    if int(llm.max_tokens) <= 0:
        raise ValueError("max_tokens must be positive")
    _validate_http_url(settings.fhir_base_url, "FHIR base URL")
    ensure_endpoint_allowed(
        settings.fhir_base_url,
        allow_external=settings.allow_external_endpoints,
        label="FHIR endpoint",
    )


class SettingsService:
    """Thread-safe local settings store."""

    def __init__(self, path: Path | str | None = None) -> None:
        env_path = os.getenv("MEDNAV_SETTINGS_FILE")
        self.path = Path(path or env_path or DEFAULT_SETTINGS_PATH)
        self._lock = threading.RLock()
        self._settings = self._load()

    # ------------------------------------------------------------------ persistence
    def _load(self) -> Settings:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                settings = Settings.model_validate(data)
                validate_settings(settings)
                return settings
            except Exception as exc:  # noqa: BLE001 - fall back to env defaults
                logger.warning("Could not load settings file %s: %s", self.path, exc)
        settings = settings_from_env()
        try:
            validate_settings(settings)
        except Exception as exc:  # noqa: BLE001 - keep app usable with invalid env
            logger.warning("Invalid environment defaults: %s", exc)
            settings = Settings()
        return settings

    def _save(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(settings.model_dump(mode="json"), indent=2), encoding="utf-8")
        tmp.replace(self.path)

    # ------------------------------------------------------------------ reads
    def get_settings(self) -> Settings:
        with self._lock:
            return self._settings.model_copy(deep=True)

    def public_settings(self, settings: Settings | None = None) -> dict[str, Any]:
        """Settings safe to send to the UI (API key masked)."""
        current = settings or self.get_settings()
        return {
            "llm": {
                "base_url": current.llm.base_url,
                "model": current.llm.model,
                "temperature": current.llm.temperature,
                "max_tokens": current.llm.max_tokens,
                "api_key_set": bool(current.llm.api_key),
            },
            "fhir_base_url": current.fhir_base_url,
            "allow_external_endpoints": current.allow_external_endpoints,
            "show_external_endpoint_banner": bool(current.allow_external_endpoints),
            "presets": PROVIDER_PRESETS,
        }

    # ------------------------------------------------------------------ writes
    def _apply_update(self, current: Settings, update: SettingsUpdate) -> Settings:
        data = current.model_dump()
        if update.llm is not None:
            llm_patch = update.llm.model_dump(exclude_unset=True)
            for key, value in llm_patch.items():
                if value is None:
                    continue
                if key == "base_url" or key == "model":
                    value = value.strip()
                data["llm"][key] = value
        if update.fhir_base_url is not None:
            data["fhir_base_url"] = update.fhir_base_url.strip()
        if update.allow_external_endpoints is not None:
            data["allow_external_endpoints"] = bool(update.allow_external_endpoints)
        candidate = Settings.model_validate(data)
        validate_settings(candidate)
        return candidate

    def preview_settings(self, update: SettingsUpdate) -> Settings:
        """Validate an update without persisting it (used by Test Connection)."""
        with self._lock:
            return self._apply_update(self._settings, update)

    def update_settings(self, update: SettingsUpdate) -> Settings:
        with self._lock:
            candidate = self._apply_update(self._settings, update)
            self._save(candidate)
            self._settings = candidate
            return candidate.model_copy(deep=True)

    # ------------------------------------------------------------------ client configs
    def to_llm_config(self, settings: Settings | None = None) -> LLMConfig:
        current = settings or self.get_settings()
        if not current.llm.base_url or not current.llm.model:
            raise LLMConfigError("LLM endpoint is not configured (set base_url and model in Settings)")
        return LLMConfig(
            base_url=current.llm.base_url,
            model=current.llm.model,
            api_key=current.llm.api_key or None,
            temperature=current.llm.temperature,
            max_tokens=current.llm.max_tokens,
            allow_external_endpoints=current.allow_external_endpoints,
        )

    def to_fhir_config(self, settings: Settings | None = None) -> FHIRConfig:
        current = settings or self.get_settings()
        return FHIRConfig(
            base_url=current.fhir_base_url,
            allow_external_endpoints=current.allow_external_endpoints,
        )
