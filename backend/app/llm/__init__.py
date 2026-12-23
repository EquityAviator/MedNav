"""Configurable LLM client package (P0-2). No local server is hardcoded."""

from app.llm.capability_probe import ECHO_TOOL, CapabilityReport, run_capability_probe
from app.llm.client import (
    ChatResult,
    ConfigurableLLMClient,
    LLMConfig,
    is_loopback_url,
    resolve_backend,
)
from app.llm.errors import (
    ExternalEndpointBlockedError,
    LLMConfigError,
    LLMConnectionError,
    LLMError,
    LLMHTTPError,
    LLMResponseError,
    LLMTimeoutError,
)
from app.llm.schema_normalizer import (
    MAX_DESCRIPTION_CHARS,
    normalize_response_schema,
    normalize_schema,
    normalize_tool,
    normalize_tools,
    truncate_description,
)
from app.llm.tool_call_parser import (
    ToolCall,
    extract_json_value,
    parse_tool_call_from_message,
    parse_tool_call_from_response,
)

__all__ = [
    "ECHO_TOOL",
    "MAX_DESCRIPTION_CHARS",
    "CapabilityReport",
    "ChatResult",
    "ConfigurableLLMClient",
    "ExternalEndpointBlockedError",
    "LLMConfig",
    "LLMConfigError",
    "LLMConnectionError",
    "LLMError",
    "LLMHTTPError",
    "LLMResponseError",
    "LLMTimeoutError",
    "ToolCall",
    "extract_json_value",
    "is_loopback_url",
    "normalize_response_schema",
    "normalize_schema",
    "normalize_tool",
    "normalize_tools",
    "parse_tool_call_from_message",
    "parse_tool_call_from_response",
    "resolve_backend",
    "run_capability_probe",
    "truncate_description",
]
