"""Tests for the tool-call fallback parser (Architecture §4.3.2)."""

from __future__ import annotations

from app.llm.tool_call_parser import (
    extract_json_value,
    parse_tool_call_from_message,
    parse_tool_call_from_response,
)
from tests.helpers import make_completion, structured_tool_message

TOOLS = {"get_patient_data_manifest", "get_patient_fhir_resource"}


def test_structured_tool_call():
    resp = make_completion(
        structured_tool_message(
            "get_patient_data_manifest", '{"patient_id": "p1"}', call_id="call_abc"
        )
    )
    call, source = parse_tool_call_from_response(resp, TOOLS)
    assert source == "structured"
    assert call is not None
    assert call.name == "get_patient_data_manifest"
    assert call.arguments == {"patient_id": "p1"}
    assert call.source == "structured"
    assert call.raw_id == "call_abc"


def test_text_fallback_fenced_json():
    content = (
        "I will inspect the manifest.\n```json\n"
        '{"name": "get_patient_data_manifest", "arguments": {"patient_id": "p1"}}\n```'
    )
    call, source = parse_tool_call_from_message({"role": "assistant", "content": content}, TOOLS)
    assert source == "text_fallback"
    assert call is not None
    assert call.name == "get_patient_data_manifest"
    assert call.arguments == {"patient_id": "p1"}
    assert call.source == "text_fallback"


def test_text_fallback_arguments_as_json_string_and_braces_in_strings():
    content = '{"name": "get_patient_fhir_resource", "arguments": "{\\"patient_id\\": \\"p1\\", \\"note\\": \\"a } brace\\"}"}'
    call, source = parse_tool_call_from_message({"role": "assistant", "content": content}, TOOLS)
    assert source == "text_fallback"
    assert call is not None
    assert call.arguments["note"] == "a } brace"


def test_unknown_tool_is_never_returned():
    content = '{"name": "delete_everything", "arguments": {"patient_id": "p1"}}'
    call, source = parse_tool_call_from_message({"role": "assistant", "content": content}, TOOLS)
    assert call is None
    assert source == "unparseable"

    resp = make_completion(structured_tool_message("delete_everything", {}))
    call, source = parse_tool_call_from_response(resp, TOOLS)
    assert call is None
    assert source == "unparseable"


def test_malformed_arguments_and_prose_are_unparseable():
    bad_args = '{"name": "get_patient_data_manifest", "arguments": "{not json"}'
    call, source = parse_tool_call_from_message({"role": "assistant", "content": bad_args}, TOOLS)
    assert call is None
    assert source == "unparseable"

    call, source = parse_tool_call_from_message(
        {"role": "assistant", "content": "Let me think about this patient."}, TOOLS
    )
    assert call is None
    assert source == "unparseable"

    call, source = parse_tool_call_from_message({"role": "assistant", "content": ""}, TOOLS)
    assert call is None
    assert source == "unparseable"


def test_finds_inner_tool_call_object():
    content = 'Wrapper: {"note": {"name": "get_patient_data_manifest", "arguments": {"patient_id": "p9"}}}'
    call, source = parse_tool_call_from_message({"role": "assistant", "content": content}, TOOLS)
    assert source == "text_fallback"
    assert call is not None
    assert call.arguments == {"patient_id": "p9"}


def test_extract_json_value_handles_prose_and_fences():
    assert extract_json_value('```json\n{"ok": true}\n```') == {"ok": True}
    assert extract_json_value("result: {\"a\": 1} done") == {"a": 1}
    assert extract_json_value("not json") is None
