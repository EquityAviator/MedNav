"""Hybrid answering (design 09, H1): code answers first, MedGemma answers best, verifier decides."""

from __future__ import annotations

import json

import pytest

from app.agent.graph import run_agent
from app.llm.client import ChatResult
from app.llm.errors import LLMConnectionError
from tests.test_agent_graph import OBS, FakeFHIR, FakeLLM, _deps

CODE_ANSWER = "Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final."
LOOKUP = "What was the latest HbA1c?"  # router plan -> code answer exists


class ScriptedLLM(FakeLLM):
    """LM Studio-like double: planner JSON, then scripted synthesis replies in order."""

    supports_fast_json = True

    def __init__(self, replies, **kwargs):
        super().__init__(**kwargs)
        self.replies = list(replies)
        self.synthesis_prompts: list[list[dict]] = []

    async def chat(self, messages, **kwargs):
        self.calls.append(("chat", "fast", messages))
        if "Manifest:" in messages[1]["content"]:
            return self._content(json.dumps({"plan": self.plan}))
        self.synthesis_prompts.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return self._content(json.dumps({"claims": reply}) if isinstance(reply, list) else reply)

    def _content(self, text):
        return ChatResult(content=text, backend=self.backend, backend_model=self.backend_model, model=self.config.model)


def _events(deps):
    return [(e["type"], e["step"], e.get("data") or {}) for e in deps.emitter.events]


@pytest.mark.asyncio
async def test_code_answer_streams_first_then_medgemma_answers_the_question():
    llm = ScriptedLLM([[{"text": "The latest HbA1c was 7.1 % on 2026-10-01.", "fact_ids": ["fact-1"]}]])
    deps = _deps(llm=llm)
    state = await run_agent(deps, "pat-001", LOOKUP)

    assert state["answer_state"] == "grounded"
    assert state["answer_source"] == "model"
    assert state["final_answer"] == "The latest HbA1c was 7.1 % on 2026-10-01."
    assert state["draft_answer"] == CODE_ANSWER
    events = _events(deps)
    draft_at = next(i for i, e in enumerate(events) if e[0] == "flow" and "draft_answer" in e[2])
    final_at = next(i for i, e in enumerate(events) if e[0] == "final")
    assert draft_at < final_at and events[draft_at][2]["draft_answer"] == CODE_ANSWER
    # MedGemma saw the code-computed facts and was told not to do maths itself.
    prompt = llm.synthesis_prompts[0]
    assert "Never calculate" in prompt[0]["content"]
    assert "[calc-1] Only one Hemoglobin A1c result is on record" in prompt[1]["content"]


@pytest.mark.asyncio
async def test_rejected_answer_gets_one_corrective_retry_with_checker_reasons():
    wrong = [{"text": "The latest HbA1c was 9.9 % on 2026-10-01.", "fact_ids": ["fact-1"]}]
    fixed = [{"text": "The latest HbA1c was 7.1 % on 2026-10-01.", "fact_ids": ["fact-1"]}]
    llm = ScriptedLLM([wrong, fixed])
    state = await run_agent(_deps(llm=llm), "pat-001", LOOKUP)

    assert state["answer_source"] == "model"
    assert state["final_answer"] == fixed[0]["text"]
    assert state["rejected_claims"][0]["reasons"] == ["unsupported number: 9.9"]
    feedback = llm.synthesis_prompts[1][-3]["content"]  # then the JSON-only instruction and the prefill
    assert "rejected" in feedback and "unsupported number: 9.9" in feedback
    final = next(t for t in state["trace"] if t["node"] == "final_synthesis")
    assert final["retried"] is True


@pytest.mark.asyncio
async def test_code_answer_is_the_fallback_when_medgemma_stays_wrong():
    wrong = [{"text": "The latest HbA1c was 9.9 % on 2026-10-01.", "fact_ids": ["fact-1"]}]
    llm = ScriptedLLM([wrong, wrong])
    state = await run_agent(_deps(llm=llm), "pat-001", LOOKUP)

    assert state["answer_state"] == "grounded"
    assert state["answer_source"] == "code_fallback"
    assert state["final_answer"] == CODE_ANSWER
    assert state["rejected_claims"] and "9.9" in state["rejected_claims"][0]["text"]


@pytest.mark.asyncio
async def test_model_down_still_answers_from_code_without_slow_paths():
    llm = ScriptedLLM([LLMConnectionError("LM Studio not running")])
    state = await run_agent(_deps(llm=llm), "pat-001", LOOKUP)

    assert state["answer_state"] == "grounded"
    assert state["answer_source"] == "code_fallback"
    assert state["final_answer"] == CODE_ANSWER
    assert [c[1] for c in llm.calls] == ["fast"]  # router planned; one synthesis try; no tool-call rescue


@pytest.mark.asyncio
async def test_empty_model_answer_does_not_override_a_code_answer():
    llm = ScriptedLLM([[]])
    state = await run_agent(_deps(llm=llm), "pat-001", LOOKUP)
    assert state["answer_state"] == "grounded"
    assert state["answer_source"] == "code_fallback"


@pytest.mark.asyncio
async def test_trend_claims_cite_code_computed_facts_and_stay_traceable():
    older = dict(OBS, id="obs-0", effectiveDateTime="2025-10-01T09:00:00Z", valueQuantity={"value": 7.5, "unit": "%"})
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 2,
              "entry": [{"resource": OBS}, {"resource": older}]}
    claim = {"text": "HbA1c decreased by 0.4 % from 7.5 % on 2025-10-01 to 7.1 % on 2026-10-01.",
             "fact_ids": ["calc-1"]}
    llm = ScriptedLLM([[claim]])
    state = await run_agent(_deps(llm=llm, fhir=FakeFHIR(bundle=bundle)), "pat-001",
                            "How has her HbA1c changed over time?")

    assert state["answer_source"] == "model"
    assert state["claims"] == [{"text": claim["text"], "fact_ids": ["fact-2", "fact-1"], "derived_ids": ["calc-1"]}]
    assert state["derived_facts"][0]["text"].startswith("Hemoglobin A1c: 2 results from 2025-10-01 to 2026-10-01.")


@pytest.mark.asyncio
async def test_without_a_code_answer_medgemma_keeps_its_rescue_paths():
    # Open question: no template, so a prose reply falls back to the tool-call route.
    llm = ScriptedLLM(["Here is a summary of the labs.", "Still prose."])
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_state"] == "grounded"
    assert state["answer_source"] == "model"
    assert state.get("draft_answer") is None
    assert ("tool", "submit_claims") in [(c[0], c[1]) for c in llm.calls]


@pytest.mark.asyncio
async def test_hybrid_off_restores_the_code_only_answer(monkeypatch):
    monkeypatch.setenv("HYBRID_ANSWER", "0")
    llm = ScriptedLLM([])
    state = await run_agent(_deps(llm=llm), "pat-001", LOOKUP)
    assert state["final_answer"] == CODE_ANSWER
    assert state.get("answer_source") is None
    assert [c[1] for c in llm.calls] == []


@pytest.mark.asyncio
async def test_prose_reply_is_rescued_by_a_quick_json_retry_not_the_slow_path():
    good = [{"text": "The latest HbA1c was 7.1 % on 2026-10-01.", "fact_ids": ["fact-1"]}]
    llm = ScriptedLLM(["The latest HbA1c was 7.1 % on 2026-10-01.", good])
    state = await run_agent(_deps(llm=llm), "pat-001", "Give an overview of the HbA1c results.")
    assert state["answer_source"] == "model"
    assert [c[0] for c in llm.calls].count("tool") == 0
    assert llm.synthesis_prompts[1][-3] == {"role": "user", "content": "That reply was not JSON. Give the same answer as JSON only."}
    assert llm.synthesis_prompts[0][-1] == {"role": "assistant", "content": '{"claims":[{"text":"'}


@pytest.mark.asyncio
async def test_code_answer_reports_every_result_on_the_newest_date():
    same_day = [dict(OBS, id=f"obs-{i}", valueQuantity={"value": v, "unit": "%"}) for i, v in enumerate((6.4, 7.6, 6.8))]
    older = dict(OBS, id="obs-old", effectiveDateTime="2026-01-01T09:00:00Z")
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 4,
              "entry": [{"resource": r} for r in (*same_day, older)]}
    llm = ScriptedLLM([LLMConnectionError("down")])
    state = await run_agent(_deps(llm=llm, fhir=FakeFHIR(bundle=bundle)), "pat-001", LOOKUP)
    assert state["answer_source"] == "code_fallback"
    for value in ("6.4 %", "7.6 %", "6.8 %"):
        assert value in state["final_answer"]
    assert "2026-01-01" not in state["final_answer"]


@pytest.mark.asyncio
async def test_trend_question_gets_the_trend_instruction():
    llm = ScriptedLLM([[{"text": "Only one HbA1c result is on record, so no trend can be computed.",
                         "fact_ids": ["calc-1"]}]])
    state = await run_agent(_deps(llm=llm), "pat-001", "How has her HbA1c changed over time?")
    assert "asks how values changed over time" in llm.synthesis_prompts[0][1]["content"]
    assert state["answer_source"] == "model"


def test_prefilled_claims_parser_handles_real_reply_shapes():
    from app.agent.llm_calls import parse_prefilled_claims
    prefix = '{"claims":[{"text":"'
    # As measured: continuation with inline ids, no fact_ids, normal close.
    reply = 'Latest 7.6 % on 2024-01-28 [fact-1, 2]."},{"text":"Highest 7.9 % [calc-1]."}]}'
    assert [c["text"] for c in parse_prefilled_claims(reply, prefix)] == [
        "Latest 7.6 % on 2024-01-28 [fact-1, 2].", "Highest 7.9 % [calc-1]."]
    # Trailing prose after the JSON is ignored.
    assert len(parse_prefilled_claims('A."}]} I hope this helps.', prefix)) == 1
    # Cut off mid-claim by max_tokens: the partial claim is dropped.
    assert parse_prefilled_claims('A [fact-1]."},{"text":"B was 7', prefix) == [{"text": "A [fact-1]."}]
    # The model repeated the whole object.
    assert parse_prefilled_claims('{"claims":[{"text":"A","fact_ids":["fact-1"]}]}', prefix)[0]["fact_ids"] == ["fact-1"]
    assert parse_prefilled_claims("I cannot answer that.", prefix) is None


def test_inline_citations_become_fact_ids_and_are_stripped_from_text():
    from app.agent.nodes.synthesis import normalize_claims
    from app.verifier.claims import inline_fact_ids, strip_inline_fact_markers
    assert inline_fact_ids("Values [fact-17, 18, 19] and the change [calc-1].") == ["fact-17", "fact-18", "fact-19", "calc-1"]
    assert normalize_claims([{"text": "A [fact-2]."}]) == [{"text": "A [fact-2].", "fact_ids": ["fact-2"]}]
    assert normalize_claims([{"text": "A", "fact_ids": ["fact-1"]}])[0]["fact_ids"] == ["fact-1"]
    assert strip_inline_fact_markers("Values were 7 % [fact-17, 18, 19].") == "Values were 7 %."


def _two_results():
    older = {**OBS, "id": "obs-0", "effectiveDateTime": "2025-10-01T09:00:00Z",
             "valueQuantity": {**OBS["valueQuantity"], "value": 6.1}}
    bundle = {"resourceType": "Bundle", "type": "searchset", "total": 2,
              "entry": [{"resource": OBS}, {"resource": older}]}
    return FakeFHIR(bundle=bundle)


@pytest.mark.asyncio
async def test_true_trend_citing_only_the_two_results_is_accepted():
    """Regression: the claim cited both results but not calc-1, and was rejected."""
    claim = {"text": "The HbA1c increased from 6.1 % on 2025-10-01 to 7.1 % on 2026-10-01.",
             "fact_ids": ["fact-1", "fact-2"]}
    state = await run_agent(_deps(llm=ScriptedLLM([[claim]]), fhir=_two_results()), "p", "Has the HbA1c gone up?")
    assert state["answer_source"] == "model" and state["final_answer"] == claim["text"]
    false = {**claim, "text": "The HbA1c decreased from 6.1 % on 2025-10-01 to 7.1 % on 2026-10-01."}
    state = await run_agent(_deps(llm=ScriptedLLM([[false], [false]]), fhir=_two_results()), "p", "Has the HbA1c gone up?")
    assert state["answer_source"] == "code_fallback"


@pytest.mark.asyncio
async def test_computed_trend_is_shown_when_medgemma_is_unusable():
    wrong = [{"text": "The HbA1c is 9.9 %.", "fact_ids": ["fact-1"]}]
    state = await run_agent(_deps(llm=ScriptedLLM([wrong, wrong]), fhir=_two_results()), "p", "Has the HbA1c gone up?")
    assert state["answer_state"] == "grounded" and state["answer_source"] == "code_fallback"
    assert "it increased by 1 %" in state["final_answer"]
    # MedGemma saying "the facts do not answer this" is respected, not overridden.
    state = await run_agent(_deps(llm=ScriptedLLM([[]]), fhir=_two_results()), "p", "Has the HbA1c gone up?")
    assert state["answer_state"] == "no_data"


@pytest.mark.asyncio
async def test_planner_sees_code_names_and_an_unknown_filter_is_dropped():
    """Regression: a filter the patient has no records for read as "no such record"."""
    fhir = FakeFHIR()
    llm = ScriptedLLM([[]], plan=[{"resource_type": "Observation", "filter_code": "0000-0", "rationale": "x"}])
    state = await run_agent(_deps(llm=llm, fhir=fhir), "p", "How has their sugar control been?")
    prompt = next(c[2] for c in llm.calls if "Manifest:" in c[2][1]["content"])[1]["content"]
    assert '"4548-4":"' in prompt
    assert state["plan"][0]["filter_code"] is None
    assert "code" not in fhir.search_calls[0][1]


def _condition(i, name, status, year):
    return {"resourceType": "Condition", "id": f"c{i}", "code": {"text": name},
            "clinicalStatus": {"coding": [{"code": status}]}, "onsetDateTime": f"{year}-01-01",
            "recordedDate": f"{year}-01-01"}


@pytest.mark.asyncio
async def test_old_active_condition_reaches_the_model_on_a_long_chart():
    """Regression: only the newest 20 conditions were read, so heart disease from 2007 looked absent."""
    entries = [_condition(i, f"Resolved finding number {i} with a long descriptive name", "resolved", 2026 - i // 12)
               for i in range(150)]
    entries.append(_condition(999, "Ischemic heart disease", "active", 2007))
    fhir = FakeFHIR(resources=[*entries], bundle={"resourceType": "Bundle", "total": len(entries),
                                                  "entry": [{"resource": e} for e in entries]})
    llm = ScriptedLLM([[{"text": "The patient has ischemic heart disease.", "fact_ids": ["fact-151"]}]])
    state = await run_agent(_deps(llm=llm, fhir=fhir), "p", "Does the patient have heart disease?")
    prompt = llm.synthesis_prompts[0][1]["content"]
    assert "[fact-151]" in prompt and "Ischemic heart disease" in prompt
    assert "older or ended records are not listed here" in prompt
    assert len(prompt) / 4 < 3400  # the model still sees at most the 3,000-token ceiling of facts
    assert state["answer_source"] == "model"


@pytest.mark.asyncio
async def test_repeated_prose_not_found_ends_as_no_data_without_the_slow_path():
    prose = "The provided record facts do not contain any information about this."
    llm = ScriptedLLM([prose, prose], plan=[{"resource_type": "Observation", "filter_code": None, "rationale": "x"}])
    state = await run_agent(_deps(llm=llm), "p", "How has their sugar control been?")
    assert state["answer_state"] == "no_data"
    assert not any(c[0] == "tool" for c in llm.calls)
