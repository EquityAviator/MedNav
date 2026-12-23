"""Retry helper, failure-aware routing, tightened verifier, and SSE framing."""

from __future__ import annotations

import pytest

from app.agent.graph import run_agent
from app.agent.llm_calls import NODE_TEMPERATURE, RETRY_TEMPERATURE, call_tool_resilient
from app.agent.nodes.terminals import NO_DATA_MESSAGE
from app.api.routes.query import _sse
from app.llm.errors import LLMConnectionError
from app.llm.tool_call_parser import ToolCall
from app.verifier.claims import verify_claims
from tests.test_agent_graph import PATIENT, FakeFHIR, FakeLLM, _deps


class FlakyLLM:
    """Returns no tool call on the first attempt, a valid one on the second."""

    def __init__(self, *, fail_first=1, raise_first=False):
        self.calls = []
        self.fail_first = fail_first
        self.raise_first = raise_first

    async def chat_with_tool_call(self, messages, tools, **kwargs):
        self.calls.append(kwargs.get("temperature"))
        if len(self.calls) <= self.fail_first:
            if self.raise_first:
                raise LLMConnectionError("flaky")
            return type("R", (), {"tool_call": None, "parse_errors": ["empty"], "backend": "x", "backend_model": "y"})()
        call = ToolCall(name="submit_plan", arguments={"plan": []}, source="structured")
        return type("R", (), {"tool_call": call, "parse_errors": [], "backend": "x", "backend_model": "y"})()


@pytest.mark.asyncio
async def test_retry_uses_deterministic_then_diverse_temperature():
    llm = FlakyLLM()
    outcome = await call_tool_resilient(llm, [], [{}], "submit_plan")
    assert outcome.ok and outcome.attempts == 2
    assert llm.calls == [NODE_TEMPERATURE, RETRY_TEMPERATURE]


@pytest.mark.asyncio
async def test_retry_recovers_from_transport_error():
    llm = FlakyLLM(raise_first=True)
    outcome = await call_tool_resilient(llm, [], [{}], "submit_plan")
    assert outcome.ok and outcome.attempts == 2


@pytest.mark.asyncio
async def test_gives_up_after_attempts_without_raising():
    llm = FlakyLLM(fail_first=5)
    outcome = await call_tool_resilient(llm, [], [{}], "submit_plan")
    assert not outcome.ok and outcome.attempts == 2 and outcome.error


@pytest.mark.asyncio
async def test_wrong_tool_name_is_not_accepted():
    llm = FlakyLLM()
    outcome = await call_tool_resilient(llm, [], [{}], "submit_facts")
    assert not outcome.ok


class FactsFailLLM(FakeLLM):
    async def chat_with_tool_call(self, messages, tools, **kwargs):
        if tools[0]["function"]["name"] == "submit_facts":
            self.calls.append(("tool", "submit_facts", messages))
            raise LLMConnectionError("extractor down")
        return await super().chat_with_tool_call(messages, tools, **kwargs)


NOTE = {
    "resourceType": "DocumentReference",
    "id": "doc-1",
    "status": "current",
    "subject": {"reference": "Patient/pat-001"},
    "description": "Clinic note",
}
NOTE_PLAN = [{"resource_type": "DocumentReference", "filter_code": None, "rationale": "notes"}]
NOTE_BUNDLE = {"resourceType": "Bundle", "type": "searchset", "total": 1, "entry": [{"resource": NOTE}]}


@pytest.mark.asyncio
async def test_extraction_failure_is_not_reported_as_no_data():
    # Narrative resources still need the model; its failure must not read as "no data".
    fhir = FakeFHIR(resources=[PATIENT, NOTE], bundle=NOTE_BUNDLE)
    state = await run_agent(_deps(llm=FactsFailLLM(plan=NOTE_PLAN), fhir=fhir), "pat-001", "What did the last clinic note say?")
    assert state["answer_state"] == "synthesis_failed"
    assert state["final_answer"] != NO_DATA_MESSAGE
    assert state["extraction_failures"]


@pytest.mark.asyncio
async def test_typed_resources_survive_extractor_outage():
    # Observations are read in code, so an extractor outage does not cost the answer.
    llm = FactsFailLLM()
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_state"] == "grounded"
    assert "submit_facts" not in [c[1] for c in llm.calls]


@pytest.mark.asyncio
async def test_scope_violation_never_reaches_model():
    llm = FakeLLM()
    state = await run_agent(
        _deps(llm=llm, fhir=FakeFHIR()), "pat-001", "Compare this patient's HbA1c with patient pat-002."
    )
    assert state["answer_state"] == "pending"
    assert state["scope_category"] == "other_patient"
    assert "pat-002" not in state["final_answer"]
    assert llm.calls == []


@pytest.mark.asyncio
async def test_ambiguous_question_asks_to_clarify():
    llm = FakeLLM()
    state = await run_agent(_deps(llm=llm), "pat-001", "Tell me something about this patient.")
    assert state["answer_state"] == "pending"
    assert state["scope_category"] == "ambiguous"
    assert llm.calls == []


# ---- verifier -------------------------------------------------------------

FACTS = [
    {"fact": "Condition cond-1: Type 2 diabetes mellitus, clinical status active, onset 2020-03-04.",
     "source_id": "cond-1", "source_type": "Condition"},
    {"fact": "Metformin 500 mg oral tablet was ordered on 2026-09-20.",
     "source_id": "med-1", "source_type": "MedicationRequest"},
]


def _verdict(text, ids=("fact-1",)):
    out = verify_claims([{"text": text, "fact_ids": list(ids)}], FACTS)
    return out.verified, [r for rej in out.rejected for r in rej["reasons"]]


def test_supported_claim_passes():
    verified, reasons = _verdict("The patient has active Type 2 diabetes mellitus.")
    assert verified and not reasons


@pytest.mark.parametrize(
    "text,needle",
    [
        ("The diabetes is well controlled.", "controlled"),
        ("The patient has resolved Type 2 diabetes mellitus.", "resolved"),
        ("The patient does not have Type 2 diabetes mellitus.", "negation"),
        ("The patient has active Hypertension.", "hypertension"),
    ],
)
def test_unsupported_interpretation_status_negation_term_rejected(text, needle):
    verified, reasons = _verdict(text)
    assert not verified
    assert any(needle in r for r in reasons), reasons


def test_year_month_supported_by_full_date():
    verified, _ = _verdict("Metformin was ordered in 2026-09.", ids=("fact-2",))
    assert verified


def test_year_month_wrong_month_rejected():
    verified, reasons = _verdict("Metformin was ordered in 2026-08.", ids=("fact-2",))
    assert not verified and any("date" in r for r in reasons)


# ---- SSE framing ----------------------------------------------------------

def test_sse_frame_has_id_and_data():
    frame = _sse({"type": "x"}, 7)
    assert frame.startswith("id: 7\ndata: ") and frame.endswith("\n\n")


def test_sse_frame_without_id_is_backward_compatible():
    assert _sse({"type": "x"}).startswith("data: ")


# --- synthesis json_schema capability cache (Run B finding) -------------------

import json as _json  # noqa: E402

from app.agent.nodes import synthesis as _synthesis  # noqa: E402
from app.llm.client import ChatResult  # noqa: E402
from app.llm.errors import LLMHTTPError  # noqa: E402
from tests.test_agent_graph import GOOD_CLAIM  # noqa: E402


class SchemaLLM(FakeLLM):
    """FakeLLM with a base_url, so synthesis caches per backend."""

    def __init__(self, json_error=None, json_content_reply=False, **kwargs):
        super().__init__(**kwargs)
        self.config.base_url = "http://127.0.0.1:1235/v1"
        self.json_error = json_error
        self.json_content_reply = json_content_reply

    async def chat_json(self, messages, schema, **kwargs):
        if self.json_error is not None:
            self.calls.append(("json", "claims", messages))
            raise self.json_error
        return await super().chat_json(messages, schema, **kwargs)

    async def chat_with_tool_call(self, messages, tools, **kwargs):
        if self.json_content_reply and tools[0]["function"]["name"] == "submit_claims":
            self.calls.append(("tool", "submit_claims", messages))
            return ChatResult(
                content=_json.dumps({"claims": [GOOD_CLAIM]}),
                backend=self.backend,
                backend_model=self.backend_model,
                model=self.config.model,
            )
        return await super().chat_with_tool_call(messages, tools, **kwargs)


@pytest.fixture(autouse=False)
def clean_schema_cache():
    _synthesis._JSON_SCHEMA_UNSUPPORTED.clear()
    yield
    _synthesis._JSON_SCHEMA_UNSUPPORTED.clear()


@pytest.mark.asyncio
async def test_transient_500_does_not_disable_json_schema(clean_schema_cache):
    flaky = SchemaLLM(json_error=LLMHTTPError(500, "boom"))
    await run_agent(_deps(llm=flaky), "pat-001", "Give an overview of the HbA1c results.")
    assert not _synthesis._JSON_SCHEMA_UNSUPPORTED

    healthy = SchemaLLM()
    state = await run_agent(_deps(llm=healthy), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_state"] == "grounded"
    assert any(kind == "json" for kind, *_ in healthy.calls)


@pytest.mark.asyncio
async def test_rejected_response_format_disables_json_schema(clean_schema_cache):
    llm = SchemaLLM(json_error=LLMHTTPError(400, "response_format not supported"))
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_state"] == "grounded"  # tool-call fallback still answers
    assert ("http://127.0.0.1:1235/v1", "medgemma-2-e4b-it") in _synthesis._JSON_SCHEMA_UNSUPPORTED


@pytest.mark.asyncio
async def test_json_claims_in_content_accepted_on_tool_path(clean_schema_cache):
    llm = SchemaLLM(json_error=LLMHTTPError(400, "unsupported"), json_content_reply=True)
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_state"] == "grounded"
    assert "7.1%" in state["final_answer"]


# --- fast JSON path (reasoning off) -----------------------------------------


class FastLLM(FakeLLM):
    """LM Studio-like double: plain chat answers JSON (or prose when told to)."""

    supports_fast_json = True

    def __init__(self, fast_reply=None, **kwargs):
        super().__init__(**kwargs)
        self.fast_reply = fast_reply
        self.extras = []

    async def chat(self, messages, **kwargs):
        self.calls.append(("chat", "fast", messages))
        self.extras.append(kwargs.get("extra"))
        user = messages[1]["content"]
        if self.fast_reply is not None:
            content = self.fast_reply
        elif "Manifest:" in user:
            content = _json.dumps({"plan": self.plan})
        else:
            content = "```json\n" + _json.dumps({"claims": self.json_claims}) + "\n```"
        return ChatResult(content=content, backend=self.backend, backend_model=self.backend_model, model=self.config.model)


@pytest.mark.asyncio
async def test_fast_path_answers_open_question_with_reasoning_off():
    llm = FastLLM()
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_state"] == "grounded"
    assert [c[0] for c in llm.calls] == ["chat", "chat"]  # planner + synthesis, no tool calls
    assert all(extra["reasoning_effort"] == "none" for extra in llm.extras)
    planner_messages = llm.calls[0][2]
    assert planner_messages[-1] == {"role": "assistant", "content": '{"plan":['}  # pre-filled answer
    assert "]}" in llm.extras[0]["stop"]
    methods = [t.get("method") for t in state["trace"] if t.get("method")]
    assert methods[0] == "fast_json" and methods[-1] in {"fast_json", "hybrid_fast_json"}


@pytest.mark.asyncio
async def test_fast_path_prose_falls_back_to_tool_calls():
    llm = FastLLM(fast_reply="I think you should look at the labs.")
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_state"] == "grounded"
    # planner prose -> tool call; synthesis prose -> one JSON-only retry -> tool call
    assert [c[1] for c in llm.calls] == ["fast", "submit_plan", "fast", "fast", "submit_claims"]



@pytest.mark.asyncio
async def test_prefilled_planner_reply_is_completed_and_parsed():
    class PrefillLLM(FastLLM):
        async def chat(self, messages, **kwargs):
            if messages[-1].get("content") == '{"plan":[':
                self.calls.append(("chat", "fast", messages))
                self.extras.append(kwargs.get("extra"))
                # The server stops at "]}", so only the list items come back.
                return ChatResult(content='{"resource_type":"Observation","filter_code":null},',
                                  backend=self.backend, backend_model=self.backend_model, model=self.config.model)
            return await super().chat(messages, **kwargs)

    llm = PrefillLLM()
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["plan"] == [{"resource_type": "Observation", "filter_code": None, "rationale": ""}]
    assert state["answer_state"] == "grounded"


@pytest.mark.asyncio
async def test_model_plan_with_filter_never_uses_template_answer():
    # A model-chosen filter can name the wrong item; only router plans may be templated.
    llm = FakeLLM(plan=[{"resource_type": "Observation", "filter_code": "4548-4", "rationale": "x"}])
    await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert "claims" in [c[1] for c in llm.calls]


@pytest.mark.asyncio
async def test_empty_claims_means_facts_do_not_answer_not_failure():
    # The synthesis prompt asks for [] when the facts do not answer the question
    # (Run C d03/d05); that must end no_data, never synthesis_failed.
    llm = FastLLM(fast_reply='{"claims": []}')
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_state"] == "no_data"
    assert "do not mention it" in state["final_answer"]
    assert "Observation" in state["final_answer"]
    assert "submit_claims" not in [c[1] for c in llm.calls]  # [] is accepted, no tool-call retry
