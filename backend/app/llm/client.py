"""Configurable OpenAI-compatible LLM client (P0-2, Architecture §4.3).

- Fully configurable endpoint: base_url, optional api_key, model, temperature,
  max_tokens. No local server is hardcoded.
- Schema normalization runs before every model call.
- Tool-call fallback parsing runs after every model call, with one narrowed
  retry when the response is unparseable.
- Optional ``response_format: json_schema`` support for structured output.
- Loopback-only privacy guard: non-loopback base URLs are blocked unless
  ``allow_external_endpoints`` is explicitly enabled.
- Resolves the ``backend`` label from the base URL for event attribution.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlparse

import httpx

from app.cache.sqlite_cache import SQLiteLLMCache
from app.config.net_guard import ensure_endpoint_allowed, is_loopback_url
from app.llm.errors import (
    ExternalEndpointBlockedError,
    LLMConfigError,
    LLMConnectionError,
    LLMHTTPError,
    LLMResponseError,
    LLMTimeoutError,
)
from app.llm.schema_normalizer import normalize_response_schema, normalize_tools
from app.llm.tool_call_parser import (
    ToolCall,
    extract_json_value,
    first_message,
    parse_tool_call_from_response,
)

ToolCallSource = Literal["structured", "text_fallback", "unparseable", "none"]

_KNOWN_CLOUD_HOSTS = ("api.openai.com", "api.anthropic.com", "generativelanguage.googleapis.com")


def resolve_backend(base_url: str) -> str:
    """Map a base URL to a canonical backend label for event attribution.

    Allowed labels (Architecture §4.5): lm_studio | ollama | vllm | cloud | custom.
    """
    try:
        parsed = urlparse(base_url)
    except ValueError:
        return "custom"
    host = (parsed.hostname or "").strip().lower()
    port = parsed.port

    if is_loopback_url(base_url):
        if port == 1234:
            return "lm_studio"
        if port == 11434:
            return "ollama"
        if port == 8001:
            return "vllm"
        return "custom"

    if host in _KNOWN_CLOUD_HOSTS or host.endswith(".openai.com"):
        return "cloud"
    return "custom"


@dataclass(frozen=True)
class LLMConfig:
    """Runtime configuration for a single LLM endpoint."""

    base_url: str
    model: str
    api_key: str | None = None
    temperature: float = 0.4
    max_tokens: int = 2048
    timeout_seconds: float = 120.0
    allow_external_endpoints: bool = False

    def validate(self) -> None:
        if not isinstance(self.base_url, str) or not self.base_url.strip():
            raise LLMConfigError("LLM base_url is required")
        if urlparse(self.base_url).scheme not in ("http", "https"):
            raise LLMConfigError(f"LLM base_url must be http(s): {self.base_url!r}")
        if not isinstance(self.model, str) or not self.model.strip():
            raise LLMConfigError("LLM model is required")
        if not (0.0 <= float(self.temperature) <= 2.0):
            raise LLMConfigError("temperature must be between 0.0 and 2.0")
        if int(self.max_tokens) <= 0:
            raise LLMConfigError("max_tokens must be positive")
        try:
            ensure_endpoint_allowed(
                self.base_url,
                allow_external=self.allow_external_endpoints,
                label="LLM endpoint",
            )
        except ExternalEndpointBlockedError as exc:
            raise ExternalEndpointBlockedError(str(exc)) from exc

    @property
    def chat_completions_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/chat/completions"


@dataclass
class ChatResult:
    """Result of one model call, including observability data."""

    content: str
    tool_call: ToolCall | None = None
    tool_call_source: ToolCallSource = "none"
    raw_message: dict[str, Any] = field(default_factory=dict)
    raw_response: dict[str, Any] = field(default_factory=dict)
    backend: str = "custom"
    backend_model: str = ""
    model: str = ""
    normalized_tools: list[dict[str, Any]] | None = None
    parse_errors: list[str] = field(default_factory=list)
    structured_data: Any | None = None
    latency_ms: int = 0
    usage: dict[str, Any] = field(default_factory=dict)
    attempts: int = 1
    status_code: int = 200
    cache_hit: bool = False


def _cacheable(payload: dict[str, Any], data: dict[str, Any]) -> bool:
    """Cache only deterministic calls that produced something usable.

    A sampled (temperature > 0) answer must not be replayed as if it were the
    only answer, and a cut-off or empty reply must not be replayed at all: the
    retry would then get the same failure back from the cache.
    """
    try:
        if float(payload.get("temperature", 1.0)) != 0.0:
            return False
        choice = (data.get("choices") or [{}])[0]
    except (TypeError, ValueError, IndexError, AttributeError):
        return False
    if not isinstance(choice, dict) or choice.get("finish_reason") == "length":
        return False
    message = choice.get("message") or {}
    if message.get("tool_calls"):
        return True
    content = message.get("content")
    return isinstance(content, str) and "{" in content


class ConfigurableLLMClient:
    """Async OpenAI-compatible client with normalization, fallback parsing and retry."""

    def __init__(
        self,
        config: LLMConfig,
        *,
        http_client: httpx.AsyncClient | None = None,
        cache: SQLiteLLMCache | None = None,
    ) -> None:
        config.validate()
        self.config = config
        self.backend = resolve_backend(config.base_url)
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=config.timeout_seconds)
        # The response cache is on by default (roadmap L6): every agent call is a
        # temperature-0 call whose prompt embeds the patient facts it depends on, so a
        # changed record changes the key. Set LLM_CACHE_ENABLED=0 to turn it off.
        if cache is None and os.getenv("LLM_CACHE_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}:
            cache = SQLiteLLMCache()
        self._cache = cache
        self._last_cache_hit = False

    @property
    def supports_fast_json(self) -> bool:
        """LM Studio honours ``reasoning_effort: none`` on plain chat calls.

        MedGemma 2 E4B otherwise spends ~150-650 hidden reasoning tokens per call
        (5-20 s at ~30 tok/s). The switch is ignored when tools or response_format
        are sent, so the fast path is a plain chat call that asks for JSON only.
        Set LLM_FAST_JSON=0 to disable.
        """
        if os.getenv("LLM_FAST_JSON", "1").strip().lower() in {"0", "false", "no", "off"}:
            return False
        return self.backend == "lm_studio"

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> ConfigurableLLMClient:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    # ------------------------------------------------------------------ helpers
    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def _build_payload(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        response_format: dict[str, Any] | None,
        temperature: float | None,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": self.config.max_tokens if max_tokens is None else max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if response_format is not None:
            payload["response_format"] = response_format
        return payload

    async def _post(self, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
        url = self.config.chat_completions_url
        cache_model = f"{self.config.base_url.rstrip('/')}|{self.config.model}"
        if self._cache is not None:
            cached = self._cache.get(cache_model, payload)
            if cached is not None:
                self._last_cache_hit = True
                return cached, 200
        self._last_cache_hit = False
        try:
            response = await self._http.post(url, json=payload, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"LLM request timed out: {url}") from exc
        except httpx.RequestError as exc:
            raise LLMConnectionError(f"LLM server unreachable at {url}: {exc}") from exc

        if response.status_code >= 400:
            raise LLMHTTPError(response.status_code, response.text, url)
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMResponseError("LLM server returned non-JSON response") from exc
        if not isinstance(data, dict):
            raise LLMResponseError("LLM response is not a JSON object")
        if self._cache is not None and _cacheable(payload, data):
            self._cache.set(cache_model, payload, data)
        return data, response.status_code

    def _result_from_response(
        self,
        data: dict[str, Any],
        status_code: int,
        *,
        normalized_tools: list[dict[str, Any]] | None,
        latency_ms: int,
        attempts: int,
        parse_errors: list[str],
    ) -> ChatResult:
        message = first_message(data)
        if not message:
            raise LLMResponseError("LLM response is missing choices[0].message")
        content = message.get("content")
        if not isinstance(content, str):
            content = ""
        tool_call: ToolCall | None = None
        source: ToolCallSource = "none"
        if normalized_tools is not None:
            names = {t["function"]["name"] for t in normalized_tools}
            tool_call, source = parse_tool_call_from_response(data, names)
        served_model = data.get("model") if isinstance(data.get("model"), str) else ""
        return ChatResult(
            content=content,
            tool_call=tool_call,
            tool_call_source=source,
            raw_message=message,
            raw_response=data,
            backend=self.backend,
            backend_model=served_model or self.config.model,
            model=self.config.model,
            normalized_tools=normalized_tools,
            parse_errors=list(parse_errors),
            latency_ms=latency_ms,
            usage=data.get("usage") if isinstance(data.get("usage"), dict) else {},
            attempts=attempts,
            status_code=status_code,
            cache_hit=self._last_cache_hit,
        )

    # ------------------------------------------------------------------ public API
    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> ChatResult:
        """Single model call. Normalizes tools, parses any tool call (no retry)."""
        normalized_tools = normalize_tools(tools) if tools else None
        payload = self._build_payload(messages, normalized_tools, response_format, temperature, max_tokens)
        if extra:
            payload.update(extra)
        started = time.perf_counter()
        data, status_code = await self._post(payload)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return self._result_from_response(
            data,
            status_code,
            normalized_tools=normalized_tools,
            latency_ms=latency_ms,
            attempts=1,
            parse_errors=[],
        )

    async def chat_with_tool_call(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        max_retries: int = 1,
    ) -> ChatResult:
        """Call the model expecting a tool call, with fallback parsing + one narrowed retry."""
        if not tools:
            raise ValueError("tools must not be empty for chat_with_tool_call")

        normalized_tools = normalize_tools(tools)
        tool_names = [t["function"]["name"] for t in normalized_tools]
        payload = self._build_payload(messages, normalized_tools, None, temperature, max_tokens)

        parse_errors: list[str] = []
        started = time.perf_counter()
        data, status_code = await self._post(payload)
        latency_ms = int((time.perf_counter() - started) * 1000)
        result = self._result_from_response(
            data,
            status_code,
            normalized_tools=normalized_tools,
            latency_ms=latency_ms,
            attempts=1,
            parse_errors=parse_errors,
        )
        if result.tool_call is not None:
            return result

        parse_errors.append(_unparseable_note(1, result.content))

        retries = 0
        while retries < max_retries:
            retries += 1
            narrowed = (
                "Your previous response did not contain a valid tool call. "
                f"Return only a tool call for one of: {', '.join(tool_names)}. "
                "Do not include prose."
            )
            retry_messages: list[dict[str, Any]] = [*messages]
            if result.content:
                retry_messages.append({"role": "assistant", "content": result.content})
            retry_messages.append({"role": "system", "content": narrowed})
            retry_payload = self._build_payload(retry_messages, normalized_tools, None, temperature, max_tokens)

            started = time.perf_counter()
            data, status_code = await self._post(retry_payload)
            latency_ms += int((time.perf_counter() - started) * 1000)
            result = self._result_from_response(
                data,
                status_code,
                normalized_tools=normalized_tools,
                latency_ms=latency_ms,
                attempts=1 + retries,
                parse_errors=parse_errors,
            )
            if result.tool_call is not None:
                return result
            parse_errors.append(_unparseable_note(1 + retries, result.content))

        result.parse_errors = parse_errors
        result.tool_call_source = "unparseable"
        return result

    async def chat_json(
        self,
        messages: list[dict[str, Any]],
        schema: dict[str, Any],
        *,
        name: str = "response",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ChatResult:
        """Request structured JSON output via ``response_format: json_schema``."""
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": name,
                "strict": True,
                "schema": normalize_response_schema(schema),
            },
        }
        result = await self.chat(
            messages,
            response_format=response_format,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        parsed = extract_json_value(result.content)
        if isinstance(parsed, dict):
            result.structured_data = parsed
        elif result.content.strip():
            result.parse_errors.append(f"structured output was not valid JSON: {result.content[:200]!r}")
        return result


def _unparseable_note(attempt: int, content: str) -> str:
    snippet = (content or "").strip().replace("\n", " ")[:300]
    return f"attempt {attempt}: unparseable tool call (content={snippet!r})"
