"""Health endpoints (P0-5)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Request

from app.config.service import SettingsService
from app.fhir.client import FHIRClient

router = APIRouter(tags=["health"])

SERVICE_VERSION = "1.0.0"


@router.get("/api/health")
async def health(request: Request) -> dict[str, Any]:
    """Liveness + configured FHIR reachability. Never raises."""
    service: SettingsService = request.app.state.settings_service
    payload: dict[str, Any] = {
        "status": "ok",
        "service": "mednav-backend",
        "version": SERVICE_VERSION,
        "fhir": None,
    }
    try:
        fhir_config = service.to_fhir_config()
        async with FHIRClient(fhir_config) as client:
            report = await client.check_health()
        payload["fhir"] = asdict(report)
        if report.status != "ok":
            payload["status"] = "degraded"
    except Exception as exc:  # noqa: BLE001 - health endpoint must stay available
        payload["status"] = "degraded"
        payload["fhir"] = {"reachable": False, "status": "error", "error": str(exc)}
    return payload
