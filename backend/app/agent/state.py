"""Typed AgentState (P1-3, Architecture §4.2).

Accumulating list fields use ``Annotated[..., operator.add]`` so LangGraph
reducers never overwrite prior values:
messages, retrieved_facts, retrieval_gaps, parse_errors, raw_resource_ids,
sources, trace (plus truncation_notes for the "N of M" disclosure).

answer_state values:
"pending" | "grounded" | "no_data" | "source_unavailable" | "synthesis_failed"
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, NotRequired, TypedDict

AnswerState = Literal[
    "pending",
    "grounded",
    "no_data",
    "source_unavailable",
    "synthesis_failed",
]


class PlanItem(TypedDict):
    resource_type: str          # e.g. "Observation"
    filter_code: str | None     # e.g. LOINC code, or None
    rationale: str              # short reason the planner selected this type


class Fact(TypedDict):
    fact: str                   # the extracted clinical fact, one sentence
    source_id: str              # FHIR resource id
    source_type: str            # FHIR resourceType
    provenance: Literal["record", "guideline"]
    truncated: bool             # True if the source bundle was pre-truncated
    extraction: NotRequired[str]  # "code" when read by the deterministic mapper
    data: NotRequired[dict[str, Any]]  # typed values (date, code, value, unit) for code-side maths


class Claim(TypedDict):
    text: str
    fact_ids: list[str]


class AgentState(TypedDict, total=False):
    # conversation
    messages: Annotated[list[dict[str, Any]], operator.add]
    patient_id: str
    question: str

    # discovery
    manifest: dict[str, Any] | None
    manifest_error: str | None

    # planning
    plan: list[PlanItem]
    plan_valid: bool
    plan_error: str | None
    plan_source: str              # "router" (code) or "model" (LLM planner)
    facts_do_not_answer: bool     # model read the facts and found none relevant
    no_records_of_type: bool      # router asked for a type the patient has none of
    current_index: int

    # retrieval + fact extraction
    retrieved_facts: Annotated[list[Fact], operator.add]
    retrieval_gaps: Annotated[list[str], operator.add]
    parse_errors: Annotated[list[str], operator.add]
    raw_resource_ids: Annotated[list[str], operator.add]
    truncation_notes: Annotated[list[str], operator.add]

    # per-iteration scratch (overwritten each loop, never accumulated)
    current_bundle: list[dict[str, Any]]
    current_truncated: bool
    current_note: str | None

    # reliability + scope (Run A fix window)
    planner_failed: bool
    extraction_failures: Annotated[list[str], operator.add]
    scope_category: str | None
    scope_message: str | None

    # synthesis
    final_answer: str | None
    synthesis_error: str | None
    claims: list[Claim]
    rejected_claims: list[dict[str, Any]]
    claim_stats: dict[str, Any]
    answer_source: str            # "model" (MedGemma, verified) or "code_fallback"; unset on legacy path
    derived_facts: list[dict[str, Any]]  # code-computed calc-N facts (ages, series, counts)
    draft_answer: str | None      # code answer streamed before MedGemma's final answer
    sources: Annotated[list[dict[str, Any]], operator.add]
    answer_state: AnswerState

    # observability
    current_step: str
    backend: str
    backend_model: str
    trace: Annotated[list[dict[str, Any]], operator.add]


def initial_state(patient_id: str, question: str) -> AgentState:
    """Build a fresh AgentState with every field initialized."""
    return {
        "messages": [{"role": "user", "content": question}],
        "patient_id": patient_id,
        "question": question,
        "manifest": None,
        "manifest_error": None,
        "plan": [],
        "plan_valid": False,
        "plan_error": None,
        "current_index": 0,
        "retrieved_facts": [],
        "retrieval_gaps": [],
        "parse_errors": [],
        "raw_resource_ids": [],
        "truncation_notes": [],
        "current_bundle": [],
        "current_truncated": False,
        "current_note": None,
        "planner_failed": False,
        "extraction_failures": [],
        "scope_category": None,
        "scope_message": None,
        "final_answer": None,
        "synthesis_error": None,
        "claims": [],
        "rejected_claims": [],
        "claim_stats": {},
        "sources": [],
        "answer_state": "pending",
        "current_step": "",
        "backend": "",
        "backend_model": "",
        "trace": [],
    }
