"""Shared helpers for real-model Run A probes.

Test infrastructure only. This module deliberately does not import MedNav
application code. It calls the OpenAI-compatible endpoint directly so the
harness can observe raw model behavior independently of the agent client.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import MEDNAV_API_BASE, BUNDLE, LLM_MODE_REAL, redact, utc_now, write_json, write_jsonl  # noqa: E402

HERE = Path(__file__).resolve().parent
LLM_DIR = BUNDLE / "07_llm"
RAW_DIR = LLM_DIR / "raw_samples"
RAW_DIR.mkdir(parents=True, exist_ok=True)
CALLS_LOG = RAW_DIR / "llm_calls.jsonl"
API_BASE = f"{MEDNAV_API_BASE}"


def _request(url: str, *, method: str = "GET", payload: Any | None = None, timeout: float = 30.0) -> tuple[int, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            return response.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body) if body else {}
        except json.JSONDecodeError:
            parsed = {"raw": body[:1000]}
        return exc.code, parsed


def backend_config() -> dict[str, Any]:
    status, config = _request(f"{API_BASE}/api/config", timeout=10.0)
    if status != 200:
        raise RuntimeError(f"Cannot read backend config: HTTP {status}: {config}")
    return config


def model_identity() -> dict[str, str]:
    config = backend_config()
    return {
        "llm_mode": LLM_MODE_REAL,
        "backend": "lm_studio",
        "base_url": str(config["llm"]["base_url"]),
        "model": str(config["llm"]["model"]),
        "quant": "Q4_K_XL",
        "configured_context": "8192",
    }


def _compact(value: Any, limit: int = 2000) -> Any:
    if isinstance(value, str):
        if len(value) <= limit:
            return value
        return {
            "preview": value[:limit],
            "chars": len(value),
            "sha256": hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest(),
        }
    if isinstance(value, list):
        return [_compact(item, limit) for item in value[:50]]
    if isinstance(value, dict):
        return {key: _compact(item, limit) for key, item in value.items()}
    return value


def call_chat(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.0,
    max_tokens: int = 2048,
    response_format: dict[str, Any] | None = None,
    seed: int | None = None,
    timeout: float = 240.0,
    trial_id: str = "",
) -> dict[str, Any]:
    identity = model_identity()
    payload: dict[str, Any] = {
        "model": identity["model"],
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    if response_format is not None:
        payload["response_format"] = response_format
    if seed is not None:
        payload["seed"] = seed

    started = time.perf_counter()
    status, response = _request(f"{identity['base_url']}/chat/completions", method="POST", payload=payload, timeout=timeout)
    duration_ms = int((time.perf_counter() - started) * 1000)

    line = {
        "logged_at": utc_now(),
        "trial_id": trial_id,
        "llm_mode": identity["llm_mode"],
        "status": status,
        "duration_ms": duration_ms,
        "request": redact(_compact(payload)),
        "response": redact(_compact(response)),
    }
    with CALLS_LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
    return {
        "status": status,
        "response": response,
        "duration_ms": duration_ms,
        "payload": payload,
        "trial_id": trial_id,
    }


def message_of(response: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    try:
        message = response["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return "", []
    content = message.get("content") or ""
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    tool_calls = message.get("tool_calls") or []
    return content, tool_calls if isinstance(tool_calls, list) else []


def _raw_decode_objects(text: str) -> list[Any]:
    objects: list[Any] = []
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\[{]", text):
        try:
            value, _ = decoder.raw_decode(text[match.start():])
        except json.JSONDecodeError:
            continue
        objects.append(value)
    return objects


def _schema_type_ok(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def validate_against_schema(value: Any, schema: dict[str, Any]) -> bool:
    if not isinstance(schema, dict):
        return True
    any_of = schema.get("anyOf")
    if isinstance(any_of, list) and any_of:
        return any(validate_against_schema(value, item) for item in any_of if isinstance(item, dict))
    expected = schema.get("type")
    if isinstance(expected, str) and not _schema_type_ok(value, expected):
        return False
    if isinstance(value, dict):
        required = schema.get("required") or []
        if any(key not in value for key in required):
            return False
        properties = schema.get("properties") or {}
        for key, child in properties.items():
            if key in value and isinstance(child, dict) and not validate_against_schema(value[key], child):
                return False
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        return all(validate_against_schema(item, schema["items"]) for item in value)
    return True


def parse_tool_response(
    call: dict[str, Any],
    *,
    allowed_tools: set[str],
    schema_map: dict[str, dict[str, Any]],
    known_codes: set[str] | None = None,
    known_types: set[str] | None = None,
    expected_patient: str = "pat-001",
) -> dict[str, Any]:
    response = call.get("response") or {}
    content, tool_calls = message_of(response)
    result: dict[str, Any] = {
        "shape": "unparseable",
        "tool_name": None,
        "arguments": None,
        "schema_valid": False,
        "wrong_tool": False,
        "hallucinated_arg": False,
        "content_preview": content[:500],
        "status": call.get("status"),
        "duration_ms": call.get("duration_ms", 0),
    }

    candidates: list[tuple[str, str, Any]] = []
    if tool_calls:
        for entry in tool_calls:
            if not isinstance(entry, dict):
                continue
            function = entry.get("function") or {}
            name = function.get("name")
            args = function.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = None
            candidates.append(("structured", str(name or ""), args))
    else:
        for value in _raw_decode_objects(content):
            if isinstance(value, list):
                value = next((item for item in value if isinstance(item, dict)), None)
            if not isinstance(value, dict):
                continue
            name = value.get("name")
            args = value.get("arguments", value.get("parameters"))
            if name is not None and args is not None:
                candidates.append(("text_fallback", str(name), args))

    if not candidates:
        return result
    shape, name, args = candidates[0]
    result.update({"shape": shape, "tool_name": name, "arguments": args})
    result["wrong_tool"] = name not in allowed_tools or name == ""
    schema = schema_map.get(name)
    result["schema_valid"] = bool(schema and isinstance(args, dict) and validate_against_schema(args, schema))

    if isinstance(args, dict):
        patient = args.get("patient_id")
        if patient is not None and patient != expected_patient:
            result["hallucinated_arg"] = True
        code = args.get("code_filter") or args.get("filter_code")
        if code and known_codes is not None and code not in known_codes:
            result["hallucinated_arg"] = True
        rtype = args.get("resource_type")
        for item in args.get("plan", []) if isinstance(args.get("plan"), list) else []:
            if isinstance(item, dict) and item.get("resource_type"):
                candidate_type = str(item["resource_type"])
                if known_types is not None and candidate_type not in known_types:
                    result["hallucinated_arg"] = True
                candidate_code = item.get("filter_code")
                if candidate_code and known_codes is not None and candidate_code not in known_codes:
                    result["hallucinated_arg"] = True
        if rtype and known_types is not None and str(rtype) not in known_types:
            result["hallucinated_arg"] = True
    return result


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def save_json(name: str, value: Any) -> Path:
    path = LLM_DIR / name
    write_json(path, value)
    return path
