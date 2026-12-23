"""Configuration endpoints (P0-4, P0-5): read/write settings, presets, connection tests."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.config.models import (
    PROVIDER_PRESETS,
    FHIRTestRequest,
    LLMSettingsUpdate,
    SettingsUpdate,
)
from app.config.service import SettingsService
from app.fhir.client import FHIRClient
from app.fhir.errors import FHIRConfigError
from app.llm.capability_probe import run_capability_probe
from app.llm.client import ConfigurableLLMClient
from app.llm.errors import ExternalEndpointBlockedError, LLMConfigError

router = APIRouter(prefix="/api/config", tags=["config"])


def _service(request: Request) -> SettingsService:
    return request.app.state.settings_service


@router.get("")
async def get_config(request: Request) -> dict[str, Any]:
    return _service(request).public_settings()


@router.get("/presets")
async def get_presets() -> dict[str, Any]:
    return {"presets": PROVIDER_PRESETS}


@router.put("")
async def update_config(update: SettingsUpdate, request: Request) -> dict[str, Any]:
    service = _service(request)
    try:
        settings = service.update_settings(update)
    except (ValueError, ExternalEndpointBlockedError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return service.public_settings(settings)


@router.post("/test-llm")
async def test_llm(
    request: Request,
    update: LLMSettingsUpdate | None = None,
) -> dict[str, Any]:
    """Run the startup capability probe against current or unsaved LLM settings."""
    service = _service(request)
    try:
        settings = (
            service.preview_settings(SettingsUpdate(llm=update)) if update is not None else service.get_settings()
        )
        config = service.to_llm_config(settings)
        async with ConfigurableLLMClient(config) as client:
            report = await run_capability_probe(client)
    except (ValueError, LLMConfigError, ExternalEndpointBlockedError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return report.to_dict()


@router.post("/test-fhir")
async def test_fhir(
    request: Request,
    body: FHIRTestRequest | None = None,
) -> dict[str, Any]:
    """Check the configured (or supplied, unsaved) FHIR base URL."""
    service = _service(request)
    try:
        settings = (
            service.preview_settings(SettingsUpdate(fhir_base_url=body.fhir_base_url))
            if body is not None and body.fhir_base_url is not None
            else service.get_settings()
        )
        config = service.to_fhir_config(settings)
        async with FHIRClient(config) as client:
            health = await client.check_health()
    except (ValueError, FHIRConfigError, ExternalEndpointBlockedError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return asdict(health)
