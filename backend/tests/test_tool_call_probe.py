"""Tests for the P0-6 tool-call reliability probe harness."""

from __future__ import annotations

import httpx
import pytest
import respx

from app.eval.tool_call_probe import (
    PROMPTS,
    run_probe,
    run_probe_for_backend,
    validate_call,
)
from app.llm.client import LLMConfig
from app.llm.tool_call_parser import ToolCall
from tests.helpers import make_completion, structured_tool_message

BASE = "http://127.0.0.1:1234/v1"
URL = f"{BASE}/chat/completions"


def test_validate_call():
    prompt = PROMPTS[0]
    good = ToolCall(name="get_patient_data_manifest", arguments={"patient_id": "pat-001"}, source="structured")
    assert validate_call(good, prompt) == (True, True)

    wrong_patient = ToolCall(
        name="get_patient_data_manifest", arguments={"patient_id": "pat-999"}, source="structured"
    )
    assert validate_call(wrong_patient, prompt) == (True, False)

    missing_arg = ToolCall(name="get_patient_data_manifest", arguments={}, source="structured")
    assert validate_call(missing_arg, prompt) == (False, False)

    wrong_tool = ToolCall(name="get_patient_fhir_resource", arguments={"patient_id": "pat-001"}, source="structured")
    assert validate_call(wrong_tool, prompt) == (False, False)

    unknown_tool = ToolCall(name="not_a_tool", arguments={}, source="structured")
    assert validate_call(unknown_tool, prompt) == (False, False)
    assert validate_call(None, prompt) == (False, False)

    extra_arg = ToolCall(
        name="get_patient_data_manifest",
        arguments={"patient_id": "pat-001", "bogus": "x"},
        source="structured",
    )
    assert validate_call(extra_arg, prompt) == (False, False)

    wrong_type = ToolCall(
        name="get_patient_data_manifest", arguments={"patient_id": 123}, source="structured"
    )
    assert validate_call(wrong_type, prompt) == (False, False)


def test_prompt_set_is_ten_with_both_tools():
    assert len(PROMPTS) == 10
    tools = {p.expected_tool for p in PROMPTS}
    assert tools == {"get_patient_data_manifest", "get_patient_fhir_resource"}
    assert len({p.id for p in PROMPTS}) == 10


@pytest.mark.asyncio
async def test_probe_classifies_structured_fallback_and_unparseable():
    prompt = PROMPTS[0]
    responses = [
        # structured valid
        httpx.Response(
            200,
            json=make_completion(
                structured_tool_message("get_patient_data_manifest", {"patient_id": "pat-001"})
            ),
        ),
        # text fallback valid
        httpx.Response(
            200,
            json=make_completion(
                {
                    "content": '{"name": "get_patient_data_manifest", "arguments": {"patient_id": "pat-001"}}'
                }
            ),
        ),
        # unparseable prose
        httpx.Response(200, json=make_completion({"content": "I need more information first."})),
        # structured but schema invalid (missing required arg)
        httpx.Response(
            200,
            json=make_completion(structured_tool_message("get_patient_data_manifest", {})),
        ),
    ]
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(URL).mock(side_effect=responses)
        result = await run_probe_for_backend(
            "lm_studio",
            LLMConfig(base_url=BASE, model="medgemma-2-e4b"),
            trials=4,
            prompts=[prompt],
        )

    assert len(route.calls) == 4
    payload = route.calls[0].request.content.decode()
    assert "anyOf" not in payload  # schemas normalized before every call
    assert result.total_calls == 4
    assert result.structured_count == 2
    assert result.structured_valid_count == 1
    assert result.text_fallback_count == 1
    assert result.text_fallback_valid_count == 1
    assert result.unparseable_count == 1
    assert result.schema_invalid_count == 1
    assert result.expected_match_count == 2
    assert result.structured_valid_pct == 25.0
    assert result.requires_fallback_parser is True
    # valid_with_fallback = (1 structured + 1 text fallback) / 4 = 50% < 80%
    assert result.supported_with_fallback is False

    data = result.to_dict()
    assert data["percentages"]["structured_valid"] == 25.0
    assert data["percentages"]["text_fallback"] == 25.0
    assert data["percentages"]["unparseable"] == 25.0
    assert data["percentages"]["valid_with_fallback"] == 50.0


@pytest.mark.asyncio
async def test_run_probe_reports_gate_across_backends():
    good = make_completion(
        structured_tool_message("get_patient_data_manifest", {"patient_id": "pat-001"})
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.post(URL).mock(return_value=httpx.Response(200, json=good))
        mock.post("http://127.0.0.1:11434/v1/chat/completions").mock(
            return_value=httpx.Response(200, json=good)
        )
        report = await run_probe(
            [
                ("lm_studio", LLMConfig(base_url=BASE, model="medgemma-2-e4b")),
                ("ollama", LLMConfig(base_url="http://127.0.0.1:11434/v1", model="medgemma2:e4b")),
            ],
            trials=1,
            prompts=[PROMPTS[0]],
        )

    assert report["gate"]["backend_count"] == 2
    assert report["gate"]["requires_two_backends"] is True
    assert report["gate"]["any_backend_requires_fallback_parser"] is False
    assert report["gate"]["any_backend_unsupported"] is False
    for backend in report["backends"]:
        assert backend["percentages"]["structured_valid"] == 100.0
        assert backend["counts"]["expected_match"] == 1
