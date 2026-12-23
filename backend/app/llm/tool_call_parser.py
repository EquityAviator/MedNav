"""Tool-call fallback parser (Architecture §4.3.2).

Mandatory after every model call. Handles three output shapes:

1. structured    – ``message.tool_calls`` is non-empty
2. text_fallback – ``content`` contains a JSON object with ``name`` + ``arguments``
3. unparseable   – prose or malformed JSON (caller retries once with narrowing)

Security rule: a parsed tool name must be in the declared tool set before it is
ever returned for execution.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal

ToolCallSource = Literal["structured", "text_fallback", "unparseable"]


@dataclass
class ToolCall:
    """A normalized tool call ready for execution."""

    name: str
    arguments: dict[str, Any]
    source: Literal["structured", "text_fallback"]
    raw_id: str | None = None


def _iter_json_objects(text: str) -> Iterator[Any]:
    """Yield parsed JSON values found in ``text``.

    Scans every ``{`` position and extracts the balanced object, respecting
    JSON strings and escape sequences, so nested objects and prose around the
    object are handled correctly.
    """
    if not text:
        return
    length = len(text)
    for start, ch in enumerate(text):
        if ch != "{":
            continue
        depth = 0
        in_string = False
        escaped = False
        for idx in range(start, length):
            current = text[idx]
            if in_string:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    in_string = False
                continue
            if current == '"':
                in_string = True
            elif current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : idx + 1]
                    try:
                        yield json.loads(candidate)
                    except (json.JSONDecodeError, ValueError):
                        pass
                    break


def _parse_arguments(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return {}
        try:
            parsed = json.loads(stripped)
        except (json.JSONDecodeError, ValueError):
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _tool_call_from_entry(
    entry: dict[str, Any],
    tool_names: set[str],
    source: Literal["structured", "text_fallback"],
) -> ToolCall | None:
    fn = entry.get("function") if isinstance(entry.get("function"), dict) else entry
    name = fn.get("name")
    if not isinstance(name, str) or name not in tool_names:
        return None
    arguments = _parse_arguments(fn.get("arguments"))
    if arguments is None:
        return None
    raw_id = entry.get("id") if isinstance(entry.get("id"), str) else None
    return ToolCall(name=name, arguments=arguments, source=source, raw_id=raw_id)


def first_message(response: dict[str, Any]) -> dict[str, Any]:
    """Return ``choices[0].message`` or an empty dict when absent."""
    if not isinstance(response, dict):
        return {}
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        return {}
    first = choices[0]
    if not isinstance(first, dict):
        return {}
    message = first.get("message")
    return message if isinstance(message, dict) else {}


def parse_tool_call_from_message(
    message: dict[str, Any],
    tool_names: set[str],
) -> tuple[ToolCall | None, ToolCallSource]:
    """Extract a validated tool call from an OpenAI-shaped ``message`` dict."""
    if not isinstance(message, dict):
        return None, "unparseable"

    structured = message.get("tool_calls")
    if isinstance(structured, list) and structured:
        first = structured[0]
        if isinstance(first, dict):
            call = _tool_call_from_entry(first, tool_names, "structured")
            if call is not None:
                return call, "structured"
        return None, "unparseable"

    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        return None, "unparseable"

    for obj in _iter_json_objects(content):
        if not isinstance(obj, dict):
            continue
        if "name" not in obj or "arguments" not in obj:
            continue
        call = _tool_call_from_entry(obj, tool_names, "text_fallback")
        if call is not None:
            return call, "text_fallback"
    return None, "unparseable"


def parse_tool_call_from_response(
    response: dict[str, Any],
    tool_names: set[str],
) -> tuple[ToolCall | None, ToolCallSource]:
    """Extract a validated tool call from a raw chat-completions response."""
    return parse_tool_call_from_message(first_message(response), tool_names)


def extract_json_value(text: str) -> Any | None:
    """Return the first JSON object found in ``text`` (fences/prose allowed)."""
    if not isinstance(text, str) or not text.strip():
        return None
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except (json.JSONDecodeError, ValueError):
        pass
    for obj in _iter_json_objects(stripped):
        return obj
    return None
