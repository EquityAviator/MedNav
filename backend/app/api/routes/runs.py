"""Run history endpoints (local PostgreSQL, replaces Supabase)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.db.run_store import RunStore, RunStoreError

router = APIRouter(prefix="/api/runs", tags=["runs"])


class RunCreate(BaseModel):
    run_id: str = Field(min_length=1)
    patient_id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    mode: str | None = None
    status: str = "complete"
    answer_state: str | None = None
    steps: list[dict[str, Any]] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    total_latency_ms: int | None = None
    backend: str | None = None
    backend_model: str | None = None


def _store(request: Request) -> RunStore:
    return request.app.state.run_store


@router.post("")
async def create_run(request: Request, body: RunCreate) -> dict[str, Any]:
    store = _store(request)
    try:
        record = await asyncio.to_thread(store.save_run, body.model_dump())
    except RunStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return record


@router.get("")
async def list_runs(
    request: Request,
    patient_id: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
) -> dict[str, Any]:
    store = _store(request)
    try:
        runs = await asyncio.to_thread(store.list_runs, patient_id, limit)
    except RunStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"runs": runs}


@router.get("/{run_id}")
async def get_run(request: Request, run_id: str) -> dict[str, Any]:
    store = _store(request)
    try:
        record = await asyncio.to_thread(store.get_run, run_id)
    except RunStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return record
