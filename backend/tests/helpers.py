"""Shared helpers for LLM client tests."""

from __future__ import annotations

from typing import Any


def make_completion(
    message: dict[str, Any],
    *,
    model: str = "medgemma-2-e4b",
) -> dict[str, Any]:
    """Build an OpenAI-compatible chat completion response body."""
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", **message},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18},
    }


def structured_tool_message(
    name: str,
    arguments: dict[str, Any] | str,
    *,
    call_id: str = "call_1",
) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            }
        ],
    }
