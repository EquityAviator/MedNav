"""Agent query endpoints (P1-9): non-streaming result + SSE event stream."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agent.deps import AgentDeps
from app.agent.graph import run_agent
from app.config.service import SettingsService
from app.events.schema import EventEmitter
from app.fhir.client import FHIRClient
from app.fhir.errors import FHIRConfigError
from app.llm.client import ConfigurableLLMClient
from app.llm.errors import LLMConfigError
from app.verifier.claims import resolve_fact_id

router = APIRouter(prefix="/api", tags=["query"])

# Hard ceiling for one agent run (Run A p95 was ~150s, max 176s).
RUN_TIMEOUT_S = 300.0
HEARTBEAT_S = 10.0
DISCONNECT_CHECK_S = 1.0


class QueryRequest(BaseModel):
    patient_id: str = Field(min_length=1)
    question: str = Field(min_length=1)


MAX_SOURCES = 20


def _evidence_sources(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Records behind the answer first, then other records read, at most MAX_SOURCES.

    Every cited record is always kept; ``raw_resource_ids`` still lists all that were read.
    """
    facts = state.get("retrieved_facts") or []
    cited = set()
    for claim in state.get("claims") or []:
        for fact_id in claim.get("fact_ids") or []:
            index = resolve_fact_id(fact_id, len(facts))
            if index is not None:
                cited.add((facts[index].get("source_type"), facts[index].get("source_id")))
    sources = state.get("sources") or []
    first = [s for s in sources if (s.get("resource_type"), s.get("resource_id")) in cited]
    rest = [s for s in sources if s not in first]
    return first + rest[: max(0, MAX_SOURCES - len(first))]


def _result_payload(state: dict[str, Any], *, as_event: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "answer_state": state.get("answer_state"),
        "final_answer": state.get("final_answer"),
        "claims": state.get("claims", []),
        "rejected_claims": state.get("rejected_claims", []),
        "claim_stats": state.get("claim_stats", {}),
        "sources": _evidence_sources(state),
        "retrieval_gaps": state.get("retrieval_gaps", []),
        "parse_errors": state.get("parse_errors", []),
        "truncation_notes": state.get("truncation_notes", []),
        "raw_resource_ids": state.get("raw_resource_ids", []),
        "backend": state.get("backend", ""),
        "backend_model": state.get("backend_model", ""),
        "trace": state.get("trace", []),
        # Hybrid answering (H1): who wrote the answer, the code-computed facts it
        # could cite, and the code answer that was shown first.
        "answer_source": state.get("answer_source"),
        "derived_facts": state.get("derived_facts", []),
        "draft_answer": state.get("draft_answer"),
    }
    if as_event:
        payload = {
            "type": "result",
            "event_id": str(uuid.uuid4()),
            "timestamp": datetime.now(UTC).isoformat(),
            **payload,
        }
    return payload


def _sse(payload: dict[str, Any], event_id: int | None = None) -> str:
    """One SSE frame; ``id:`` lets clients resume/de-duplicate, ``event:`` aids filtering."""
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}data: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"


def _clients(request: Request) -> tuple[ConfigurableLLMClient, FHIRClient]:
    service: SettingsService = request.app.state.settings_service
    try:
        llm_config = service.to_llm_config()
        fhir_config = service.to_fhir_config()
        return ConfigurableLLMClient(llm_config), FHIRClient(fhir_config)
    except (LLMConfigError, FHIRConfigError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/query")
async def query(request: Request, body: QueryRequest) -> dict[str, Any]:
    """Run one agent query and return the final state summary."""
    llm, fhir = _clients(request)
    async with llm, fhir:
        deps = AgentDeps(llm=llm, fhir=fhir, emitter=EventEmitter())
        try:
            state = await asyncio.wait_for(
                run_agent(deps, body.patient_id.strip(), body.question.strip()),
                timeout=RUN_TIMEOUT_S,
            )
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail="Agent run exceeded its time limit") from exc
    return _result_payload(dict(state))


@router.post("/query/stream")
async def query_stream(request: Request, body: QueryRequest) -> StreamingResponse:
    """Run one agent query and stream structured events via Server-Sent Events."""
    llm, fhir = _clients(request)

    async def event_stream() -> AsyncIterator[str]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        async def sink(event: dict[str, Any]) -> None:
            await queue.put(event)

        async with llm, fhir:
            emitter = EventEmitter(sink=sink)
            deps = AgentDeps(llm=llm, fhir=fhir, emitter=emitter)
            task = asyncio.create_task(run_agent(deps, body.patient_id.strip(), body.question.strip()))
            loop = asyncio.get_running_loop()
            started = last_sent = last_check = loop.time()
            seq = 0
            try:
                while True:
                    if task.done() and queue.empty():
                        break
                    now = loop.time()
                    if now - started > RUN_TIMEOUT_S:
                        raise TimeoutError()
                    if now - last_check >= DISCONNECT_CHECK_S:
                        last_check = now
                        if await request.is_disconnected():
                            return  # finally-block cancels the run; no wasted model time
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=0.05)
                    except TimeoutError:
                        if now - last_sent >= HEARTBEAT_S:
                            last_sent = now
                            yield ": keep-alive\n\n"
                        continue
                    seq += 1
                    last_sent = loop.time()
                    yield _sse(event, seq)
                state = await task
                seq += 1
                yield _sse(_result_payload(dict(state), as_event=True), seq)
            except TimeoutError:
                yield _sse(
                    {
                        "type": "error",
                        "event_id": str(uuid.uuid4()),
                        "timestamp": datetime.now(UTC).isoformat(),
                        "step": "final_synthesis",
                        "summary": "Agent run exceeded its time limit",
                        "data": {"error": f"timeout after {int(RUN_TIMEOUT_S)}s"},
                    },
                    seq + 1,
                )
            except Exception as exc:  # noqa: BLE001 - surface a clean SSE error
                yield _sse(
                    {
                        "type": "error",
                        "event_id": str(uuid.uuid4()),
                        "timestamp": datetime.now(UTC).isoformat(),
                        "step": "final_synthesis",
                        "summary": f"Agent run failed: {type(exc).__name__}",
                        "data": {"error": str(exc)},
                    },
                    seq + 1,
                )
            finally:
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except (asyncio.CancelledError, Exception):  # noqa: BLE001
                        pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
