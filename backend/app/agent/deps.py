"""Runtime dependencies injected into agent nodes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent.gateway import GuardedLLM
from app.config.defaults import MAX_CONTEXT_TOKENS
from app.events.schema import EventEmitter


@dataclass
class AgentDeps:
    llm: Any                      # ConfigurableLLMClient (or test double)
    fhir: Any                     # FHIRClient (or test double)
    emitter: EventEmitter = field(default_factory=EventEmitter)
    max_context_tokens: int = MAX_CONTEXT_TOKENS

    def __post_init__(self) -> None:
        # Every model call in a run shares one budget, deadline and breaker.
        if not isinstance(self.llm, GuardedLLM):
            self.llm = GuardedLLM(self.llm)
        backend = getattr(self.llm, "backend", "") or "custom"
        config = getattr(self.llm, "config", None)
        model = getattr(config, "model", "") if config is not None else ""
        if self.emitter.backend in ("", "custom"):
            self.emitter.backend = backend
        if not self.emitter.backend_model:
            self.emitter.backend_model = model or ""


def trace_entry(node: str, **extra: Any) -> dict[str, Any]:
    """One trace record per node execution (accumulated via reducer)."""
    return {"node": node, **extra}
