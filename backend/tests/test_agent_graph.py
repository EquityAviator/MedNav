"""End-to-end tests for the LangGraph agent (typed state, reducers, terminals)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agent.deps import AgentDeps
from app.agent.graph import run_agent
from app.agent.nodes.terminals import (
    CLARIFY_MESSAGE,
    NO_DATA_MESSAGE,
    SOURCE_UNAVAILABLE_MESSAGE,
)
from app.events.schema import EventEmitter
from app.fhir.errors import FHIRConnectionError
from app.llm.client import ChatResult
from app.llm.errors import LLMConnectionError, LLMHTTPError
from app.llm.tool_call_parser import ToolCall

PATIENT = {
    "resourceType": "Patient",
    "id": "pat-001",
    "identifier": [{"value": "MRN-1001", "type": {"coding": [{"code": "MR"}]}}],
    "name": [{"given": ["Ada"], "family": "Lovelace"}],
    "gender": "female",
    "birthDate": "1985-06-15",
}

OBS = {
    "resourceType": "Observation",
    "id": "obs-1",
    "status": "final",
    "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4"}], "text": "Hemoglobin A1c"},
    "subject": {"reference": "Patient/pat-001"},
    "effectiveDateTime": "2026-10-01T09:00:00Z",
    "valueQuantity": {"value": 7.1, "unit": "%"},
}

GOOD_CLAIM = {"text": "Hemoglobin A1c was 7.1% on 2026-10-01.", "fact_ids": ["fact-1"]}
BAD_CLAIM = {"text": "Hemoglobin A1c was 9.9% on 2026-10-01.", "fact_ids": ["fact-1"]}
DEFAULT_FACTS = [
    {
        "fact": "Hemoglobin A1c was 7.1% on 2026-10-01.",
        "source_id": "obs-1",
        "source_type": "Observation",
    }
]
DEFAULT_PLAN = [{"resource_type": "Observation", "filter_code": None, "rationale": "labs"}]


class FakeLLM:
    def __init__(
        self,
        *,
        plan=None,
        facts=None,
        json_claims=None,
        tool_claims=None,
        fail_json=False,
        fail_tool_claims=False,
        fail_plan=False,
    ):
        self.backend = "lm_studio"
        self.config = SimpleNamespace(model="medgemma-2-e4b-it")
        self.backend_model = "medgemma-2-e4b-it"
        self.calls = []
        self.plan = DEFAULT_PLAN if plan is None else plan
        self.facts = DEFAULT_FACTS if facts is None else facts
        self.json_claims = [GOOD_CLAIM] if json_claims is None else json_claims
        self.tool_claims = [GOOD_CLAIM] if tool_claims is None else tool_claims
        self.fail_json = fail_json
        self.fail_tool_claims = fail_tool_claims
        self.fail_plan = fail_plan

    def _result(self, tool_call=None, structured_data=None):
        return ChatResult(
            content="",
            tool_call=tool_call,
            tool_call_source="structured" if tool_call else "none",
            backend=self.backend,
            backend_model=self.backend_model,
            model=self.config.model,
            structured_data=structured_data,
            usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        )

    async def chat_with_tool_call(self, messages, tools, **kwargs):
        name = tools[0]["function"]["name"]
        self.calls.append(("tool", name, messages))
        if name == "submit_plan":
            if self.fail_plan:
                raise LLMConnectionError("planner down")
            return self._result(
                tool_call=ToolCall(name="submit_plan", arguments={"plan": self.plan}, source="structured")
            )
        if name == "submit_facts":
            return self._result(
                tool_call=ToolCall(name="submit_facts", arguments={"facts": self.facts}, source="structured")
            )
        if name == "submit_claims":
            if self.fail_tool_claims:
                raise LLMConnectionError("synthesis down")
            return self._result(
                tool_call=ToolCall(
                    name="submit_claims", arguments={"claims": self.tool_claims}, source="structured"
                )
            )
        raise AssertionError(f"unexpected tool: {name}")

    async def chat_json(self, messages, schema, **kwargs):
        self.calls.append(("json", "claims", messages))
        if self.fail_json:
            raise LLMHTTPError(400, "response_format unsupported")
        return self._result(structured_data={"claims": self.json_claims})

    async def chat(self, messages, **kwargs):
        raise AssertionError("unexpected plain chat call")


class FakeFHIR:
    def __init__(self, *, resources=None, bundle=None, manifest_error=None, search_error=None):
        self.resources = [PATIENT, OBS] if resources is None else resources
        self.bundle = bundle or {
            "resourceType": "Bundle",
            "type": "searchset",
            "total": 1,
            "entry": [{"resource": OBS}],
        }
        self.manifest_error = manifest_error
        self.search_error = search_error
        self.search_calls = []

    async def get_patient_everything(self, patient_id, resource_types=None):
        if self.manifest_error:
            raise self.manifest_error
        return self.resources

    async def search_bundle(self, resource_type, *, params=None, count=None):
        self.search_calls.append((resource_type, params))
        if self.search_error:
            raise self.search_error
        return self.bundle


def _deps(llm=None, fhir=None):
    return AgentDeps(llm=llm or FakeLLM(), fhir=fhir or FakeFHIR(), emitter=EventEmitter())


@pytest.mark.asyncio
async def test_grounded_end_to_end_with_events_and_sources():
    llm, fhir = FakeLLM(), FakeFHIR()
    deps = AgentDeps(llm=llm, fhir=fhir, emitter=EventEmitter())
    state = await run_agent(deps, "pat-001", "Give an overview of the HbA1c results.")

    assert state["answer_state"] == "grounded"
    assert "7.1%" in state["final_answer"]
    assert "2026-10-01" in state["final_answer"]
    assert state["claims"] == [GOOD_CLAIM]
    assert state["rejected_claims"] == []
    assert state["claim_stats"] == {"pre_verifier": 1, "post_verifier": 1, "rejected": 0}
    assert state["sources"] == [
        {"resource_type": "Observation", "resource_id": "obs-1", "label": "Observation/obs-1"}
    ]
    assert state["retrieved_facts"][0]["provenance"] == "record"
    assert state["retrieved_facts"][0]["truncated"] is False
    assert state["raw_resource_ids"] == ["obs-1"]
    assert state["backend"] == "lm_studio"
    assert state["backend_model"] == "medgemma-2-e4b-it"

    nodes = [entry["node"] for entry in state["trace"]]
    assert nodes == [
        "generate_manifest_tool_call",
        "execute_manifest_tool",
        "screen_scope",
        "identify_relevant_resource_types",
        "validate_plan",
        "generate_resource_tool_call",
        "execute_resource_tool",
        "summarize_retrieved_facts",
        "advance_or_synthesize",
        "final_synthesis",
    ]
    assert [c[1] for c in llm.calls] == ["submit_plan", "claims"]

    resource_type, params = fhir.search_calls[0]
    assert resource_type == "Observation"
    assert params["_sort"] == "-date"
    assert params["_count"] == "20"
    assert "code" not in params
    assert params["_total"] == "accurate"

    events = deps.emitter.events
    assert events
    for event in events:
        assert event["event_id"]
        assert event["timestamp"]
        assert event["backend"] == "lm_studio"
        assert event["backend_model"] == "medgemma-2-e4b-it"
        assert event["type"] in {"step_start", "step_complete", "flow", "final", "error"}
    assert any(e["type"] == "final" for e in events)
    assert any(e["step"] == "manifest" and e["direction"] == "model_to_fhir" for e in events)
    synthesis_complete = next(
        e
        for e in events
        if e["type"] == "step_complete" and e["step"] == "final_synthesis"
    )
    assert synthesis_complete["data"]["usage"] == {
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "total_tokens": 150,
    }


@pytest.mark.asyncio
async def test_no_data_when_no_records_and_no_synthesis_call():
    empty_bundle = {"resourceType": "Bundle", "type": "searchset", "total": 0, "entry": []}
    llm = FakeLLM()
    deps = _deps(llm=llm, fhir=FakeFHIR(resources=[PATIENT, OBS], bundle=empty_bundle))
    state = await run_agent(deps, "pat-001", "Give an overview of the labs.")

    assert state["answer_state"] == "no_data"
    assert state["final_answer"] == NO_DATA_MESSAGE
    assert state["retrieved_facts"] == []
    assert [c[1] for c in llm.calls] == ["submit_plan"]
    assert any(e["type"] == "final" and e["data"].get("answer_state") == "no_data" for e in deps.emitter.events)


@pytest.mark.asyncio
async def test_manifest_error_routes_to_source_unavailable():
    llm = FakeLLM()
    deps = _deps(llm=llm, fhir=FakeFHIR(manifest_error=FHIRConnectionError("connection refused")))
    state = await run_agent(deps, "pat-001", "Give an overview of the labs.")

    assert state["answer_state"] == "source_unavailable"
    assert state["final_answer"] == SOURCE_UNAVAILABLE_MESSAGE
    assert "No matching records" not in state["final_answer"]
    assert llm.calls == []
    assert state["manifest_error"]
    assert any(e["type"] == "error" and e["step"] == "manifest" for e in deps.emitter.events)


@pytest.mark.asyncio
async def test_retrieval_failure_for_all_plan_items_is_source_unavailable():
    llm = FakeLLM()
    fhir = FakeFHIR(search_error=FHIRConnectionError("timeout"))
    deps = _deps(llm=llm, fhir=fhir)
    state = await run_agent(deps, "pat-001", "Give an overview of the labs.")

    assert state["answer_state"] == "source_unavailable"
    assert state["final_answer"] == SOURCE_UNAVAILABLE_MESSAGE
    assert len(state["retrieval_gaps"]) == 1
    assert "submit_facts" not in [c[1] for c in llm.calls]


@pytest.mark.asyncio
async def test_unknown_planned_type_routes_to_clarify():
    llm = FakeLLM(plan=[{"resource_type": "ImagingStudy", "filter_code": None, "rationale": "imaging"}])
    fhir = FakeFHIR()
    deps = _deps(llm=llm, fhir=fhir)
    state = await run_agent(deps, "pat-001", "Give an overview of the imaging studies.")

    assert state["answer_state"] == "pending"
    assert state["final_answer"] == CLARIFY_MESSAGE
    assert state["plan_valid"] is False
    assert state["plan_error"] and "ImagingStudy" in state["plan_error"]
    assert fhir.search_calls == []
    assert [c[1] for c in llm.calls] == ["submit_plan"]


@pytest.mark.asyncio
async def test_synthesis_failure_returns_raw_facts_with_banner():
    llm = FakeLLM(fail_json=True, fail_tool_claims=True)
    deps = _deps(llm=llm)
    state = await run_agent(deps, "pat-001", "Give an overview of the HbA1c results.")

    assert state["answer_state"] == "synthesis_failed"
    assert state["final_answer"].startswith("Synthesis unavailable")
    assert "Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final. (Observation/obs-1)" in state["final_answer"]
    assert state["retrieved_facts"]
    assert any(e["type"] == "final" and e["data"].get("answer_state") == "synthesis_failed" for e in deps.emitter.events)


@pytest.mark.asyncio
async def test_json_schema_failure_falls_back_to_tool_claims():
    llm = FakeLLM(fail_json=True)
    deps = _deps(llm=llm)
    state = await run_agent(deps, "pat-001", "Give an overview of the HbA1c results.")

    assert state["answer_state"] == "grounded"
    assert [c[1] for c in llm.calls] == ["submit_plan", "claims", "submit_claims"]


@pytest.mark.asyncio
async def test_unsupported_claim_is_stripped_before_display():
    llm = FakeLLM(json_claims=[GOOD_CLAIM, BAD_CLAIM])
    deps = _deps(llm=llm)
    state = await run_agent(deps, "pat-001", "Give an overview of the HbA1c results.")

    assert state["answer_state"] == "grounded"
    assert "7.1%" in state["final_answer"]
    assert "9.9%" not in state["final_answer"]
    assert state["claim_stats"] == {"pre_verifier": 2, "post_verifier": 1, "rejected": 1}
    assert len(state["rejected_claims"]) == 1
    assert any("unsupported number: 9.9" in r for r in state["rejected_claims"][0]["reasons"])


@pytest.mark.asyncio
async def test_all_claims_rejected_routes_to_synthesis_failed():
    llm = FakeLLM(json_claims=[BAD_CLAIM])
    deps = _deps(llm=llm)
    state = await run_agent(deps, "pat-001", "Give an overview of the HbA1c results.")

    assert state["answer_state"] == "synthesis_failed"
    assert state["final_answer"].startswith("Synthesis unavailable")
    assert "9.9%" not in state["final_answer"]
    assert "Hemoglobin A1c (LOINC 4548-4) was 7.1 %" in state["final_answer"]
    assert state["claim_stats"] == {"pre_verifier": 1, "post_verifier": 0, "rejected": 1}


@pytest.mark.asyncio
async def test_truncated_bundle_marks_facts_and_surfaces_note():
    resources = []
    for i in range(60):
        resources.append(
            {
                "resourceType": "Observation",
                "id": f"obs-{i}",
                "status": "final",
                "code": {"coding": [{"code": "4548-4"}], "text": "Hemoglobin A1c"},
                "effectiveDateTime": f"2026-10-{(i % 28) + 1:02d}T09:00:00Z",
                "valueQuantity": {"value": 7.0, "unit": "%"},
                "note": [{"text": "n" * 120}],
            }
        )
    bundle = {
        "resourceType": "Bundle",
        "type": "searchset",
        "total": 143,
        "entry": [{"resource": r} for r in resources],
    }
    facts = [{"fact": "Hemoglobin A1c was 7.0%.", "source_id": "obs-0", "source_type": "Observation"}]
    claims = [{"text": "Hemoglobin A1c was 7.0%.", "fact_ids": ["fact-1"]}]
    llm = FakeLLM(plan=[{"resource_type": "Observation", "filter_code": None, "rationale": "labs"}], facts=facts, json_claims=claims)
    deps = _deps(llm=llm, fhir=FakeFHIR(bundle=bundle))
    state = await run_agent(deps, "pat-001", "Give an overview of the HbA1c trend.")

    assert state["answer_state"] == "grounded"
    assert state["retrieved_facts"][0]["truncated"] is True
    assert "Note: Showing the" in state["final_answer"]
    assert "most recent of 143 Observation resources." in state["final_answer"]
    assert state["truncation_notes"]

    # Typed Observations are read in code: no extraction call, and only the
    # budgeted (newest) resources became facts.
    assert "submit_facts" not in [c[1] for c in llm.calls]
    assert 0 < len(state["retrieved_facts"]) < 60


@pytest.mark.asyncio
async def test_planner_failure_is_synthesis_failed_not_clarify():
    """A model failure must never be presented as an ambiguous question or as no data."""
    llm = FakeLLM(fail_plan=True)
    deps = _deps(llm=llm)
    state = await run_agent(deps, "pat-001", "Give an overview of the labs.")

    assert state["answer_state"] == "synthesis_failed"
    assert state["final_answer"] != CLARIFY_MESSAGE
    assert "not the same as 'no data'" in state["final_answer"]
    assert any("attempt" in err for err in state["parse_errors"])
    plan_calls = [c for c in llm.calls if c[0] == "tool" and c[1] == "submit_plan"]
    assert len(plan_calls) == 2  # deterministic attempt + one retry


# --- template answers from code-read facts (roadmap Q1) ----------------------

FILTERED_PLAN = [{"resource_type": "Observation", "filter_code": "4548-4", "rationale": "labs"}]


@pytest.mark.asyncio
async def test_simple_lookup_is_answered_without_any_model_call(monkeypatch):
    monkeypatch.setenv("HYBRID_ANSWER", "0")  # legacy flow: template answer, no model call
    # Router plans it (HbA1c -> Observation + LOINC filter), the mapper reads it,
    # the template answers it: zero model calls.
    llm = FakeLLM()
    fhir = FakeFHIR()
    state = await run_agent(_deps(llm=llm, fhir=fhir), "pat-001", "What was the latest HbA1c?")
    assert state["answer_state"] == "grounded"
    assert llm.calls == []
    assert fhir.search_calls[0][1]["code"].startswith("4548-4")
    assert state["final_answer"] == "Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final."
    assert state["claims"] == [{"text": state["final_answer"], "fact_ids": ["fact-1"]}]
    methods = {t.get("method") for t in state["trace"]}
    assert {"router", "deterministic", "template"} <= methods


@pytest.mark.asyncio
async def test_latest_picks_newest_of_several_results(monkeypatch):
    monkeypatch.setenv("HYBRID_ANSWER", "0")  # legacy flow: template answer, no model call
    newer = dict(OBS, id="obs-2", effectiveDateTime="2026-11-15T09:00:00Z", valueQuantity={"value": 6.8, "unit": "%"})
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 2,
              "entry": [{"resource": newer}, {"resource": OBS}]}
    llm = FakeLLM()
    state = await run_agent(_deps(llm=llm, fhir=FakeFHIR(bundle=bundle)), "pat-001", "Most recent HbA1c?")
    assert "6.8 %" in state["final_answer"] and "2026-11-15" in state["final_answer"]
    assert llm.calls == []


@pytest.mark.asyncio
async def test_router_type_without_records_is_no_data_not_clarify():
    llm = FakeLLM()
    state = await run_agent(_deps(llm=llm), "pat-001", "What allergies are recorded?")
    assert state["answer_state"] == "no_data"
    assert llm.calls == []
    assert any("AllergyIntolerance" in n for n in state["truncation_notes"])


@pytest.mark.asyncio
async def test_open_question_over_many_results_still_uses_model():
    newer = dict(OBS, id="obs-2", effectiveDateTime="2026-11-15T09:00:00Z")
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 2,
              "entry": [{"resource": newer}, {"resource": OBS}]}
    llm = FakeLLM(plan=FILTERED_PLAN)
    await run_agent(_deps(llm=llm, fhir=FakeFHIR(bundle=bundle)), "pat-001", "How has HbA1c changed?")
    assert "claims" in [c[1] for c in llm.calls]
