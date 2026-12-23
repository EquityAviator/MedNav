"""Context ceiling enforcement (Architecture §4.2, SDLC §4.2).

Enforced in code, never in prompts:
1. The tool requests with ``_sort=-date`` and a bounded ``_count``.
2. Strip ``meta``, root narrative ``text`` (div), and bulky ``extension`` blocks.
3. Estimate tokens; keep the most recent resources until <= 3,000 tokens.
4. The caller marks Facts ``truncated: true`` when the bundle was trimmed and
   surfaces "Showing X of Y" in the final answer.

Token estimation is a deterministic chars/4 approximation (conservative for
clinical English/JSON and dependency-free).
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

from app.config.defaults import MAX_CONTEXT_TOKENS

DEFAULT_FETCH_COUNT = 20


def strip_bulky_fields(resource: dict[str, Any]) -> dict[str, Any]:
    """Return a cleaned copy of a FHIR resource for model consumption."""

    def clean(node: Any, *, is_root: bool = False) -> Any:
        if isinstance(node, dict):
            out: dict[str, Any] = {}
            for key, value in node.items():
                if key == "extension":
                    continue
                if is_root and key in ("meta", "text"):
                    continue
                out[key] = clean(value)
            return out
        if isinstance(node, list):
            return [clean(item) for item in node]
        return node

    return clean(copy.deepcopy(resource), is_root=True)


def estimate_tokens(value: Any) -> int:
    """Deterministic token estimate: ceil(chars / 4)."""
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


@dataclass
class BudgetedBundle:
    resources: list[dict[str, Any]]
    truncated: bool
    total_available: int
    shown_count: int
    estimated_tokens: int
    dropped_for_budget: int


def enforce_context_ceiling(
    resources: list[dict[str, Any]],
    *,
    total_available: int | None = None,
    max_tokens: int = MAX_CONTEXT_TOKENS,
) -> BudgetedBundle:
    """Clean resources and trim oldest entries until the bundle fits the ceiling.

    ``resources`` must be ordered newest-first (as returned by ``_sort=-date``).
    """
    cleaned = [strip_bulky_fields(r) for r in resources if isinstance(r, dict)]
    total = total_available if isinstance(total_available, int) else len(resources)
    kept = list(cleaned)
    dropped = 0
    while kept and estimate_tokens(kept) > max_tokens:
        kept.pop()  # drop the oldest entry (tail of newest-first list)
        dropped += 1
    shown = len(kept)
    truncated = shown < total or dropped > 0 or shown < len(cleaned)
    return BudgetedBundle(
        resources=kept,
        truncated=truncated,
        total_available=max(total, len(cleaned)),
        shown_count=shown,
        estimated_tokens=estimate_tokens(kept),
        dropped_for_budget=dropped,
    )
