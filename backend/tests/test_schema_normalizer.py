"""Tests for schema normalization (Architecture §4.3.1)."""

from __future__ import annotations

import pytest

from app.llm.schema_normalizer import (
    MAX_DESCRIPTION_CHARS,
    normalize_schema,
    normalize_tool,
    normalize_tools,
    truncate_description,
)


def _wrap(params: dict, description: str = "Test tool") -> dict:
    return {
        "type": "function",
        "function": {"name": "test_tool", "description": description, "parameters": params},
    }


def test_flattens_nullable_anyof_oneof_and_preserves_required():
    tool = _wrap(
        {
            "type": "object",
            "properties": {
                "code": {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "LOINC code"},
                "limit": {"oneOf": [{"type": "null"}, {"type": "integer"}]},
            },
            "required": ["code"],
        }
    )
    params = normalize_tool(tool)["function"]["parameters"]
    code = params["properties"]["code"]
    limit = params["properties"]["limit"]
    assert code["type"] == "string"
    assert "anyOf" not in code
    assert code["description"] == "LOINC code"
    assert limit["type"] == "integer"
    assert "oneOf" not in limit
    assert params["required"] == ["code"]


def test_flattens_type_list_and_allof():
    schema = {
        "type": "object",
        "properties": {
            "patient_id": {"type": ["string", "null"]},
            "note": {
                "allOf": [
                    {"type": "string", "minLength": 1},
                    {"description": "Free-text note"},
                ]
            },
        },
        "required": ["patient_id"],
    }
    out = normalize_schema(schema)
    assert out["properties"]["patient_id"]["type"] == "string"
    note = out["properties"]["note"]
    assert note["type"] == "string"
    assert note["description"] == "Free-text note"
    assert note["minLength"] == 1
    assert "allOf" not in note


def test_strips_unsupported_keywords_recursively():
    schema = {
        "type": "object",
        "definitions": {"Thing": {"type": "string"}},
        "$defs": {"Other": {"type": "number"}},
        "patternProperties": {"^x-": {"type": "string"}},
        "dependentRequired": {"a": ["b"]},
        "properties": {
            "a": {"$ref": "#/definitions/Thing", "description": "A field"},
            "b": {"type": "string", "format": "date-time"},
        },
        "required": ["a"],
    }
    out = normalize_schema(schema)
    for banned in ("definitions", "$defs", "patternProperties", "dependentRequired"):
        assert banned not in out
    assert "$ref" not in out["properties"]["a"]
    assert out["properties"]["a"]["type"] == "string"  # explicit type ensured
    assert out["properties"]["b"]["format"] == "date-time"


def test_missing_types_inferred_and_required_always_present():
    out = normalize_schema(
        {
            "type": "object",
            "properties": {
                "nested": {"properties": {"x": {"description": "no type"}}},
                "values": {"items": {"anyOf": [{"type": "number"}, {"type": "null"}]}},
            },
        }
    )
    assert out["required"] == []
    nested = out["properties"]["nested"]
    assert nested["type"] == "object"
    assert nested["properties"]["x"]["type"] == "string"
    assert nested["required"] == []
    assert out["properties"]["values"]["type"] == "array"
    assert out["properties"]["values"]["items"]["type"] == "number"


def test_description_truncation_caps_at_200_chars():
    long_text = "x" * 350
    truncated = truncate_description(long_text)
    assert len(truncated) == MAX_DESCRIPTION_CHARS
    assert truncated.endswith("…")

    tool = _wrap({"type": "object", "properties": {"a": {"type": "string", "description": long_text}}}, description=long_text)
    out = normalize_tool(tool)
    assert len(out["function"]["description"]) == MAX_DESCRIPTION_CHARS
    assert len(out["function"]["parameters"]["properties"]["a"]["description"]) == MAX_DESCRIPTION_CHARS


def test_empty_parameters_become_object_with_required_array():
    tool = {"name": "ping", "description": "Ping", "parameters": {}}
    out = normalize_tool(tool)
    assert out["type"] == "function"
    params = out["function"]["parameters"]
    assert params["type"] == "object"
    assert params["properties"] == {}
    assert params["required"] == []


def test_normalize_tools_rejects_duplicates_and_missing_name():
    with pytest.raises(ValueError):
        normalize_tools([{"name": "a"}, {"name": "a"}])
    with pytest.raises(ValueError):
        normalize_tool({"description": "no name"})
