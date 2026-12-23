"""Canonical structured event schema (P1-8, Architecture §4.5).

Every meaningful step emits:
event_id, timestamp, type, step, direction, backend, backend_model, summary, data.
`backend` is required for evaluation attribution.
"""

from __future__ import annotations

import inspect
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

EventType = Literal["step_start", "step_complete", "flow", "final", "error"]
EventStep = Literal[
    "manifest",
    "identify_resources",
    "retrieve_resource",
    "summarize_facts",
    "final_synthesis",
]
EventDirection = Literal["fhir_to_model", "model_to_fhir", "model_to_answer"]

EVENT_TYPES = frozenset({"step_start", "step_complete", "flow", "final", "error"})
EVENT_STEPS = frozenset(
    {"manifest", "identify_resources", "retrieve_resource", "summarize_facts", "final_synthesis"}
)
EVENT_DIRECTIONS = frozenset({"fhir_to_model", "model_to_fhir", "model_to_answer"})


def make_event(
    *,
    type: EventType,
    step: EventStep,
    summary: str,
    backend: str,
    backend_model: str,
    direction: EventDirection | None = None,
    data: dict[str, Any] | None = None,
    event_id: str | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Create a schema-valid event dict (validates enums and required backend)."""
    if type not in EVENT_TYPES:
        raise ValueError(f"Invalid event type: {type!r}")
    if step not in EVENT_STEPS:
        raise ValueError(f"Invalid event step: {step!r}")
    if direction is not None and direction not in EVENT_DIRECTIONS:
        raise ValueError(f"Invalid event direction: {direction!r}")
    if not isinstance(backend, str) or not backend.strip():
        raise ValueError("Event requires a non-empty backend label")
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "timestamp": timestamp or datetime.now(UTC).isoformat(),
        "type": type,
        "step": step,
        "direction": direction,
        "backend": backend,
        "backend_model": backend_model,
        "summary": summary,
        "data": data or {},
    }


@dataclass
class EventEmitter:
    """Collects events and forwards them to an optional (async) sink for SSE."""

    backend: str = "custom"
    backend_model: str = ""
    sink: Callable[[dict[str, Any]], Any] | None = None
    events: list[dict[str, Any]] = field(default_factory=list)

    def set_backend(self, backend: str, backend_model: str) -> None:
        if backend:
            self.backend = backend
        if backend_model:
            self.backend_model = backend_model

    async def emit(
        self,
        *,
        type: EventType,
        step: EventStep,
        summary: str,
        direction: EventDirection | None = None,
        data: dict[str, Any] | None = None,
        backend: str | None = None,
        backend_model: str | None = None,
    ) -> dict[str, Any]:
        event = make_event(
            type=type,
            step=step,
            summary=summary,
            direction=direction,
            data=data,
            backend=backend or self.backend,
            backend_model=backend_model if backend_model is not None else self.backend_model,
        )
        self.events.append(event)
        if self.sink is not None:
            result = self.sink(event)
            if inspect.isawaitable(result):
                await result
        return event
