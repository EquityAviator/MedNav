"""Resilient model-call helpers shared by agent nodes.

Why this exists (Run A findings): the real MedGemma Q4 model produced a usable
tool call only ~78% of the time at temperature 0.2, and a failed call used to be
indistinguishable from "no data". Professional agent stacks treat the model as an
unreliable component, so every node call goes through one place that:

* decodes deterministically first (temperature 0 — the P0-6 probe measured 100%
  structured validity at 0.0),
* retries once with a small amount of sampling diversity when the first answer
  has no usable tool call,
* never raises on a malformed answer — it returns the failure so the caller can
  route to an honest terminal instead of reporting "no data".
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from app.llm.errors import LLMConfigError, LLMError
from app.llm.tool_call_parser import ToolCall

# Deterministic decoding for planner / extractor / synthesizer: variance across
# repeated runs was 21/28 queries at temperature 0.2.
NODE_TEMPERATURE = 0.0
RETRY_TEMPERATURE = 0.3
DEFAULT_ATTEMPTS = 2


@dataclass
class ToolCallOutcome:
    tool_call: ToolCall | None = None
    result: Any = None
    parse_errors: list[str] = field(default_factory=list)
    error: str | None = None
    attempts: int = 0

    @property
    def ok(self) -> bool:
        return self.tool_call is not None


async def call_tool_resilient(
    llm: Any,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    expected_name: str,
    *,
    max_tokens: int = 2048,
    attempts: int = DEFAULT_ATTEMPTS,
) -> ToolCallOutcome:
    """Call the model for ``expected_name`` with deterministic-first retries."""
    outcome = ToolCallOutcome()
    for attempt in range(1, max(1, attempts) + 1):
        outcome.attempts = attempt
        temperature = NODE_TEMPERATURE if attempt == 1 else RETRY_TEMPERATURE
        try:
            result = await llm.chat_with_tool_call(
                messages,
                tools,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except LLMConfigError:
            raise  # misconfiguration is not retryable
        except LLMError as exc:
            outcome.error = f"{type(exc).__name__}: {exc}"
            outcome.parse_errors.append(f"attempt {attempt} failed: {outcome.error}")
            continue

        outcome.result = result
        outcome.parse_errors.extend(getattr(result, "parse_errors", []) or [])
        call = getattr(result, "tool_call", None)
        if call is not None and call.name == expected_name and isinstance(call.arguments, dict):
            outcome.tool_call = call
            outcome.error = None
            return outcome
        outcome.error = f"no usable {expected_name} tool call"
        outcome.parse_errors.append(f"attempt {attempt}: {outcome.error}")
    return outcome


# --- fast JSON path (roadmap P0 Q2/L5) ----------------------------------------

FAST_JSON_MAX_TOKENS = 700


def parse_json_object(content: Any, key: str) -> Any:
    """Return ``obj[key]`` from the first JSON object in ``content`` (fences allowed)."""
    if not isinstance(content, str) or key not in content:
        return None
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(content[start : end + 1])
    except ValueError:
        return None
    return data.get(key) if isinstance(data, dict) else None


def _parse_prefilled(content: Any, prefix: str, suffix: str, key: str) -> Any:
    """Parse a reply that continues a pre-filled ``prefix`` (or repeats it whole)."""
    if not isinstance(content, str):
        return None
    whole = parse_json_object(content, key)
    if whole is not None:
        return whole
    body = content.strip().rstrip(",")
    if body.endswith(suffix):
        body = body[: -len(suffix)]
    return parse_json_object(prefix + body + suffix, key)


# Never close a cut-off string: a claim cut mid-number ("7" of "7.6") must be dropped,
# not completed, so only structural tails are tried.
_CLAIMS_TAILS = ("", "]}", "}]}")


def parse_prefilled_claims(content: Any, prefix: str) -> list[Any] | None:
    """Claims from a reply that continues ``prefix`` (``{"claims":[{"text":"``).

    Tolerates trailing prose after the JSON and a reply cut off mid-claim (the
    partial last claim is dropped). Returns None when nothing usable is there.
    """
    if not isinstance(content, str):
        return None
    whole = parse_json_object(content, "claims")
    if isinstance(whole, list):
        return whole
    body = prefix + content.strip()
    decoder = json.JSONDecoder()
    candidates = [body + tail for tail in _CLAIMS_TAILS]
    cut = body.rfind("},{")
    if cut > 0:
        candidates.append(body[: cut + 1] + "]}")
    for candidate in candidates:
        try:
            obj, _ = decoder.raw_decode(candidate)
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("claims"), list):
            return obj["claims"]
    return None


async def call_json_fast(
    llm: Any,
    messages: list[dict[str, Any]],
    key: str,
    shape: str,
    *,
    prefill: str | None = None,
    stop: list[str] | None = None,
    parse: Any = None,
) -> tuple[Any, Any, list[str]]:
    """One plain-chat call with hidden reasoning switched off, expecting JSON.

    Returns ``(value_of_key or None, ChatResult or None, notes)``. Never raises
    for model or server trouble: the caller falls back to the tool-call path.
    Only used when the client reports ``supports_fast_json`` (LM Studio).
    """
    if not getattr(llm, "supports_fast_json", False):
        return None, None, []
    fast_messages = [
        *messages,
        {"role": "system", "content": f"Reply with JSON only, no prose, exactly this shape: {shape}"},
    ]
    extra: dict[str, Any] = {"reasoning_effort": "none"}
    if prefill:
        # Starting the answer for the model stops MedGemma's hidden reasoning pass
        # (measured: 190-500 reasoning tokens -> 0), which reasoning_effort alone
        # does not do reliably for planning prompts.
        fast_messages.append({"role": "assistant", "content": prefill})
    if stop:
        extra["stop"] = stop
    try:
        result = await llm.chat(
            fast_messages,
            temperature=NODE_TEMPERATURE,
            max_tokens=FAST_JSON_MAX_TOKENS,
            extra=extra,
        )
    except LLMConfigError:
        raise
    except LLMError as exc:
        return None, None, [f"fast json path failed: {type(exc).__name__}: {exc}"]
    content = getattr(result, "content", None)
    if parse is not None:
        value = parse(content)
    elif prefill:
        value = _parse_prefilled(content, prefill, "]}", key)
    else:
        value = parse_json_object(content, key)
    if value is None:
        return None, result, [f"fast json path: no usable '{key}' JSON in reply"]
    return value, result, []
