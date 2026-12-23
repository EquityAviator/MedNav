"""Tool / response schema normalizer (Architecture §4.3.1).

Mandatory before every model call. Small local models (E4B class) misread
advanced JSON Schema constructs; this module produces a flat, explicit schema:

- strips unsupported keywords (anyOf/oneOf/allOf/$ref/definitions/$defs/
  patternProperties/dependentRequired)
- flattens nullable unions into a single explicit type
- verifies every parameter has an explicit ``type``
- guarantees a ``required`` array (may be empty) on every object schema
- caps descriptions at 200 characters with an ellipsis

The normalizer is pure and deterministic so normalized schemas can be logged
to the trace for Debug mode inspection.
"""

from __future__ import annotations

import copy
from typing import Any

MAX_DESCRIPTION_CHARS = 200

UNSUPPORTED_KEYWORDS = frozenset(
    {
        "anyOf",
        "oneOf",
        "allOf",
        "$ref",
        "definitions",
        "$defs",
        "patternProperties",
        "dependentRequired",
    }
)

# Keywords kept after normalization: type, description, properties, required,
# items, enum, default, format, minimum, maximum, minLength, maxLength, pattern.
# Anything else is dropped so the model only sees simple schema constructs.
_VALID_TYPES = frozenset({"string", "number", "integer", "boolean", "array", "object"})


def truncate_description(text: str, limit: int = MAX_DESCRIPTION_CHARS) -> str:
    """Truncate a description to ``limit`` characters with an ellipsis."""
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _normalize_type(value: Any) -> str:
    """Return a single explicit JSON Schema type."""
    if isinstance(value, list):
        for candidate in value:
            if candidate != "null" and candidate in _VALID_TYPES:
                return candidate
        return "string"
    if isinstance(value, str) and value in _VALID_TYPES:
        return value
    return ""


def _flatten_combinators(node: dict[str, Any]) -> dict[str, Any]:
    """Flatten anyOf/oneOf/allOf into a single node (drop $ref and friends)."""
    base = {k: v for k, v in node.items() if k not in UNSUPPORTED_KEYWORDS}

    # allOf: merge every branch in order, then overlay the base node.
    if isinstance(node.get("allOf"), list) and node["allOf"]:
        merged: dict[str, Any] = {}
        for branch in node["allOf"]:
            if isinstance(branch, dict):
                merged.update(_flatten_combinators(branch))
        merged.update(base)
        base = merged

    # anyOf / oneOf: pick the first non-null branch (prefer one with a type).
    for key in ("anyOf", "oneOf"):
        options = node.get(key)
        if not isinstance(options, list) or not options:
            continue
        chosen: dict[str, Any] | None = None
        for option in options:
            if not isinstance(option, dict):
                continue
            if option.get("type") == "null":
                continue
            chosen = option
            break
        if chosen is None and isinstance(options[0], dict):
            chosen = options[0]
        if chosen is not None:
            branch = _flatten_combinators(chosen)
            branch.update(base)
            base = branch

    return base


def _infer_type(node: dict[str, Any]) -> str:
    explicit = _normalize_type(node.get("type"))
    if explicit:
        return explicit
    if "properties" in node:
        return "object"
    if "items" in node:
        return "array"
    if "enum" in node and isinstance(node["enum"], list) and node["enum"]:
        first = node["enum"][0]
        if isinstance(first, bool):
            return "boolean"
        if isinstance(first, int):
            return "integer"
        if isinstance(first, float):
            return "number"
    return "string"


def normalize_schema(node: dict[str, Any]) -> dict[str, Any]:
    """Normalize a single JSON Schema node recursively."""
    if not isinstance(node, dict):
        return {"type": "string"}

    flat = _flatten_combinators(copy.deepcopy(node))
    out: dict[str, Any] = {}

    schema_type = _infer_type(flat)
    out["type"] = schema_type

    description = flat.get("description")
    if isinstance(description, str) and description:
        out["description"] = truncate_description(description)

    if schema_type == "object":
        raw_props = flat.get("properties")
        props: dict[str, Any] = {}
        if isinstance(raw_props, dict):
            for name, child in raw_props.items():
                props[str(name)] = normalize_schema(child if isinstance(child, dict) else {})
        out["properties"] = props
        raw_required = flat.get("required")
        required: list[str] = []
        if isinstance(raw_required, list):
            for name in raw_required:
                if isinstance(name, str) and name in props and name not in required:
                    required.append(name)
        out["required"] = required

    elif schema_type == "array":
        items = flat.get("items")
        out["items"] = normalize_schema(items if isinstance(items, dict) else {"type": "string"})

    # Pass through a small set of safe, model-friendly keywords.
    for key in ("enum", "default", "format", "minimum", "maximum", "minLength", "maxLength", "pattern"):
        if key in flat:
            out[key] = flat[key]

    return out


def normalize_tool(tool: dict[str, Any]) -> dict[str, Any]:
    """Normalize one tool definition to the OpenAI ``{"type":"function"}`` shape.

    Accepts either ``{"type": "function", "function": {...}}`` or a flat
    ``{"name": ..., "description": ..., "parameters": ...}`` dict.
    """
    if not isinstance(tool, dict):
        raise ValueError("Tool definition must be a dict")

    fn_src = tool.get("function") if isinstance(tool.get("function"), dict) else tool
    name = fn_src.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Tool definition is missing a non-empty 'name'")

    description = fn_src.get("description")
    if not isinstance(description, str):
        description = ""
    description = truncate_description(description)

    raw_params = fn_src.get("parameters")
    if not isinstance(raw_params, dict) or not raw_params:
        raw_params = {"type": "object", "properties": {}, "required": []}

    parameters = normalize_schema(raw_params)
    # Parameters must always be an object with an explicit required array.
    parameters["type"] = "object"
    parameters.setdefault("properties", {})
    if not isinstance(parameters.get("required"), list):
        parameters["required"] = []

    return {
        "type": "function",
        "function": {
            "name": name.strip(),
            "description": description,
            "parameters": parameters,
        },
    }


def normalize_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize a list of tool definitions, rejecting duplicate names."""
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tool in tools:
        item = normalize_tool(tool)
        name = item["function"]["name"]
        if name in seen:
            raise ValueError(f"Duplicate tool name: {name}")
        seen.add(name)
        normalized.append(item)
    return normalized


def normalize_response_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Normalize a JSON schema used for ``response_format: json_schema``."""
    return normalize_schema(schema)
