"""Patient list + context endpoints for the frontend (Priority 2, FR-1)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.config.service import SettingsService
from app.fhir.client import FHIRClient
from app.fhir.context import build_patient_context
from app.fhir.errors import (
    FHIRConfigError,
    FHIRConnectionError,
    FHIRError,
    FHIRNotFoundError,
    FHIRTimeoutError,
)
from app.fhir.mappers import summarize_patient

router = APIRouter(prefix="/api/patients", tags=["patients"])


def _client(request: Request) -> FHIRClient:
    service: SettingsService = request.app.state.settings_service
    try:
        return FHIRClient(service.to_fhir_config())
    except (FHIRConfigError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _raise_fhir(exc: FHIRError) -> None:
    if isinstance(exc, FHIRNotFoundError):
        raise HTTPException(status_code=404, detail="Patient not found") from exc
    if isinstance(exc, (FHIRConnectionError, FHIRTimeoutError)):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("")
async def list_patients(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    name: str | None = Query(default=None),
) -> dict[str, Any]:
    """List available patients (summaries) from the local FHIR store."""
    client = _client(request)
    try:
        async with client:
            patients = await client.list_patients(limit=limit, name=name)
    except FHIRError as exc:
        _raise_fhir(exc)
    return {"patients": [summarize_patient(p) for p in patients]}


@router.get("/{patient_id}/context")
async def patient_context(request: Request, patient_id: str) -> dict[str, Any]:
    """Return the persistent Patient Context panel payload."""
    client = _client(request)
    try:
        async with client:
            resources = await client.get_patient_everything(patient_id)
    except FHIRError as exc:
        _raise_fhir(exc)
    if not resources:
        raise HTTPException(status_code=404, detail="Patient not found")
    return build_patient_context(resources, patient_id)
