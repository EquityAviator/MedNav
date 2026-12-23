"""Model gateway: per-run budget, per-call time limits and a circuit breaker.

Roadmap P0 (B1, O2, §2.4). Every model call made by the agent goes through
``GuardedLLM`` so that:

* a run cannot spend more than ``MAX_MODEL_CALLS`` model calls or run past its
  deadline (retries included), which bounds worst-case latency;
* a single hung call is cut off after ``CALL_TIMEOUT_S`` seconds;
* when the model server keeps failing (connection errors, timeouts, 5xx), the
  breaker opens and later calls fail fast for ``BREAKER_COOLDOWN_S`` seconds
  instead of each waiting for its own timeout. A 4xx or a malformed answer is
  not a server outage and never trips the breaker.

Failures surface as ``LLMError`` subclasses, so callers keep routing them to
honest terminals (never "no data").
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from app.llm.errors import LLMConnectionError, LLMError, LLMHTTPError, LLMTimeoutError

MAX_MODEL_CALLS = 10          # planner + extraction + synthesis + their retries
RUN_DEADLINE_S = 240.0        # below the API's 300 s hard timeout
CALL_TIMEOUT_S = 120.0        # one generation at ~30 tok/s with headroom
BREAKER_THRESHOLD = 3         # consecutive outage-type failures that open it
BREAKER_COOLDOWN_S = 30.0


class LLMBudgetError(LLMError):
    """The run used up its model-call budget or its deadline."""


class LLMCircuitOpenError(LLMConnectionError):
    """The model server failed repeatedly; calls are refused until cool-down ends."""


@dataclass
class _Breaker:
    failures: int = 0
    opened_at: float | None = None

    def is_open(self, now: float) -> bool:
        if self.opened_at is None:
            return False
        if now - self.opened_at >= BREAKER_COOLDOWN_S:
            self.opened_at = None  # half-open: let one call try again
            self.failures = BREAKER_THRESHOLD - 1
            return False
        return True


_BREAKERS: dict[tuple[str, str], _Breaker] = {}


def reset_breakers() -> None:
    """Close every breaker (tests, and the settings route after a config change)."""
    _BREAKERS.clear()


def _key(llm: Any) -> tuple[str, str]:
    config = getattr(llm, "config", None)
    return (str(getattr(config, "base_url", "") or ""), str(getattr(config, "model", "") or ""))


def _is_outage(exc: BaseException) -> bool:
    if isinstance(exc, LLMHTTPError):
        return exc.status_code >= 500
    return isinstance(exc, (LLMConnectionError, asyncio.TimeoutError))


@dataclass
class RunBudget:
    max_calls: int = MAX_MODEL_CALLS
    deadline_s: float = RUN_DEADLINE_S
    call_timeout_s: float = CALL_TIMEOUT_S
    started: float = field(default_factory=time.monotonic)
    calls: int = 0

    def remaining_s(self) -> float:
        return self.deadline_s - (time.monotonic() - self.started)

    def snapshot(self) -> dict[str, Any]:
        return {
            "model_calls": self.calls,
            "max_model_calls": self.max_calls,
            "elapsed_s": round(time.monotonic() - self.started, 1),
        }


class GuardedLLM:
    """Wraps an LLM client; forwards every other attribute to it unchanged."""

    _GUARDED = ("chat_with_tool_call", "chat_json", "chat")

    def __init__(self, inner: Any, budget: RunBudget | None = None) -> None:
        self._inner = inner
        self.budget = budget or RunBudget()

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if name in self._GUARDED and callable(attr):
            async def guarded(*args: Any, **kwargs: Any) -> Any:
                return await self._call(attr, *args, **kwargs)
            return guarded
        return attr

    async def _call(self, method: Any, *args: Any, **kwargs: Any) -> Any:
        budget = self.budget
        if budget.calls >= budget.max_calls:
            raise LLMBudgetError(f"model-call budget of {budget.max_calls} used up")
        remaining = budget.remaining_s()
        if remaining <= 1.0:
            raise LLMBudgetError(f"run deadline of {budget.deadline_s:.0f}s reached")

        key = _key(self._inner)
        breaker = _BREAKERS.setdefault(key, _Breaker())
        if breaker.is_open(time.monotonic()):
            raise LLMCircuitOpenError(
                "model server is failing repeatedly; calls paused "
                f"for up to {BREAKER_COOLDOWN_S:.0f}s"
            )

        budget.calls += 1
        timeout = min(budget.call_timeout_s, remaining)
        try:
            result = await asyncio.wait_for(method(*args, **kwargs), timeout=timeout)
        except TimeoutError as exc:
            self._record_failure(breaker)
            raise LLMTimeoutError(f"model call exceeded {timeout:.0f}s") from exc
        except LLMError as exc:
            if _is_outage(exc):
                self._record_failure(breaker)
            raise
        breaker.failures = 0
        breaker.opened_at = None
        return result

    @staticmethod
    def _record_failure(breaker: _Breaker) -> None:
        breaker.failures += 1
        if breaker.failures >= BREAKER_THRESHOLD:
            breaker.opened_at = time.monotonic()
