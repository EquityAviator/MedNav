"""Startup capability probe (Architecture §4.3.3, P0-2).

Runs before the first real query in a session and records:
- ``api_reachable``
- ``tools_supported_structured``
- ``tools_supported_text_fallback``
- ``json_schema_supported`` (informational; enables structured plan/claims)

If the API is unreachable the settings UI shows a connection error before any
query. If both tool-support flags are false, the backend is unsupported.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

from app.llm.client import ConfigurableLLMClient
from app.llm.errors import LLMError, LLMHTTPError
from app.llm.tool_call_parser import extract_json_value

ECHO_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "echo",
        "description": "Echo a string value back to the caller.",
        "parameters": {
            "type": "object",
            "properties": {
                "value": {"type": "string", "description": "The value to echo."},
            },
            "required": ["value"],
        },
    },
}

_JSON_PROBE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
}


@dataclass
class CapabilityReport:
    """Result of the startup capability probe."""

    api_reachable: bool
    tools_supported_structured: bool
    tools_supported_text_fallback: bool
    json_schema_supported: bool
    backend: str
    backend_model: str
    errors: list[str] = field(default_factory=list)
    latency_ms: int = 0

    @property
    def tool_calling_supported(self) -> bool:
        return self.api_reachable and (
            self.tools_supported_structured or self.tools_supported_text_fallback
        )

    @property
    def supported(self) -> bool:
        return self.api_reachable and self.tool_calling_supported

    def to_dict(self) -> dict[str, Any]:
        """Serializable report including computed capability flags."""
        data = asdict(self)
        data["tool_calling_supported"] = self.tool_calling_supported
        data["supported"] = self.supported
        return data


async def run_capability_probe(client: ConfigurableLLMClient) -> CapabilityReport:
    """Probe a configured client and return a capability report."""
    started = time.perf_counter()
    errors: list[str] = []
    report = CapabilityReport(
        api_reachable=False,
        tools_supported_structured=False,
        tools_supported_text_fallback=False,
        json_schema_supported=False,
        backend=client.backend,
        backend_model=client.config.model,
    )

    # 1. Reachability
    try:
        plain = await client.chat(
            [{"role": "user", "content": "Respond with the word ok."}],
            temperature=0.0,
            max_tokens=8,
        )
        report.api_reachable = True
        report.backend_model = plain.backend_model
    except LLMError as exc:
        errors.append(f"reachability: {exc}")
        report.errors = errors
        report.latency_ms = int((time.perf_counter() - started) * 1000)
        return report

    # 2. Tool calling (structured vs text fallback)
    try:
        tool_result = await client.chat(
            [{"role": "user", "content": "Call the echo tool with the value 'test'."}],
            tools=[ECHO_TOOL],
            temperature=0.0,
            max_tokens=128,
        )
        report.backend_model = tool_result.backend_model or report.backend_model
        if tool_result.tool_call is not None and tool_result.tool_call.name == "echo":
            if tool_result.tool_call_source == "structured":
                report.tools_supported_structured = True
            elif tool_result.tool_call_source == "text_fallback":
                report.tools_supported_text_fallback = True
        else:
            errors.append("tool probe: no valid echo tool call (structured or text fallback)")
    except LLMError as exc:
        errors.append(f"tool probe: {exc}")

    # 3. JSON schema structured output (informational)
    try:
        json_result = await client.chat(
            [{"role": "user", "content": 'Return the JSON object {"ok": true}.'}],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "probe_ok",
                    "strict": True,
                    "schema": _JSON_PROBE_SCHEMA,
                },
            },
            temperature=0.0,
            max_tokens=32,
        )
        parsed = extract_json_value(json_result.content)
        report.json_schema_supported = isinstance(parsed, dict) and "ok" in parsed
        if not report.json_schema_supported:
            errors.append("json_schema probe: response was not the requested JSON object")
    except LLMHTTPError as exc:
        # Many local servers reject response_format; not a connectivity failure.
        errors.append(f"json_schema probe: HTTP {exc.status_code}")
    except LLMError as exc:
        errors.append(f"json_schema probe: {exc}")

    report.errors = errors
    report.latency_ms = int((time.perf_counter() - started) * 1000)
    return report
