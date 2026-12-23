# ADR-002: LLM Client Transport and P0-2 Behavior

- **Date:** 2026-12-15
- **Status:** Accepted
- **Deciders:** Coding Agent (Architecture §4.3, P0-2)

## Context

The configurable LLM client must work with any OpenAI-compatible local server
(LM Studio, Ollama, vLLM, Unsloth, llama.cpp) and expose enough raw response
data to attribute events and debug tool-call failures.

## Decision

1. **Transport:** use `httpx.AsyncClient` directly against
   `{base_url}/chat/completions` instead of the `openai` SDK. We need raw JSON
   (not SDK-normalized objects) to parse all three tool-call shapes and to
   capture `backend_model`, `usage`, and raw responses for Debug mode.
2. **Schema normalization** is a pure function (`schema_normalizer.py`) run
   before every call; the normalized tools are attached to `ChatResult` and
   sent to the server.
3. **Tool-call parsing** (`tool_call_parser.py`) handles structured calls,
   text-serialized JSON, and unparseable output. `chat_with_tool_call()` does
   one narrowed retry (`max_retries=1`) and records every failed attempt in
   `parse_errors`.
4. **Security:** parsed tool names are always validated against the declared
   tool set before being returned.
5. **Structured output:** `chat_json()` sends `response_format: json_schema`
   with a normalized schema and parses the returned JSON.
6. **Capability probe:** three calls (plain, echo tool, json_schema) produce
   `CapabilityReport` with `api_reachable`, `tools_supported_structured`,
   `tools_supported_text_fallback`, and `json_schema_supported`.
7. **Privacy guard:** non-loopback `base_url` raises
   `ExternalEndpointBlockedError` unless `allow_external_endpoints=True`.
8. **Backend labels:** canonical set from Architecture §4.5:
   `lm_studio` (port 1234), `ollama` (11434), `vllm` (8001), `cloud` (known
   cloud hosts), otherwise `custom`.

## Consequences

- Tests use `respx` to mock HTTP; no real LLM server is needed for CI.
- Any OpenAI-compatible server works without code changes.
- Callers (P0-4 settings, P0-6 probe runner, P1 graph) consume `ChatResult`
  and `CapabilityReport` rather than raw HTTP.
