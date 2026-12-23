"""Distinct terminal nodes — never collapse them (Architecture §4.2).

- no_data            -> empty facts only ("No matching records found…")
- source_unavailable -> FHIR unreachable / hard error (never says "no records")
- synthesis_failed   -> raw retrieved_facts + "Synthesis unavailable" banner
- clarify            -> ask the user to narrow the query
"""

from __future__ import annotations

from typing import Any

from app.agent.deps import AgentDeps, trace_entry
from app.agent.state import AgentState
from app.verifier.claims import format_raw_facts

NO_DATA_MESSAGE = "No matching records found for this question in the selected patient."
SOURCE_UNAVAILABLE_MESSAGE = (
    "The local FHIR server could not be reached or returned an error. "
    "Check the FHIR connection."
)
SYNTHESIS_FAILED_BANNER = "Synthesis unavailable"
CLARIFY_MESSAGE = (
    "I could not match this question to the available record types for this patient. "
    "Please narrow the question — for example, name the kind of data you need "
    "(laboratory results, conditions, medications, encounters, or allergies)."
)


async def no_data(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """No relevant records: none retrieved, or none that answer the question."""
    message = NO_DATA_MESSAGE
    if state.get("facts_do_not_answer"):
        types = sorted({f.get("source_type", "") for f in state.get("retrieved_facts") or []} - {""})
        message = (
            "No records answering this question were found. "
            f"The {', '.join(types) or 'retrieved'} records that were checked do not mention it."
        )
        # "Not found" is weaker when only part of the record was read: say so.
        notes = list(dict.fromkeys(n for n in state.get("truncation_notes") or [] if n))
        if notes:
            message += " Note: " + " ".join(notes)
    await deps.emitter.emit(
        type="final",
        step="final_synthesis",
        summary=message,
        data={"answer_state": "no_data"},
    )
    return {
        "final_answer": message,
        "answer_state": "no_data",
        "current_step": "final_synthesis",
        "trace": [trace_entry("no_data")],
    }


async def source_unavailable(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """FHIR unreachable or hard error; distinct from empty results."""
    detail = state.get("manifest_error") or "; ".join(state.get("retrieval_gaps") or [])
    step = "manifest" if state.get("manifest_error") else "retrieve_resource"
    await deps.emitter.emit(
        type="error",
        step=step,
        direction="fhir_to_model",
        summary=SOURCE_UNAVAILABLE_MESSAGE,
        data={"answer_state": "source_unavailable", "detail": detail},
    )
    return {
        "final_answer": SOURCE_UNAVAILABLE_MESSAGE,
        "answer_state": "source_unavailable",
        "current_step": "final_synthesis",
        "trace": [trace_entry("source_unavailable", detail=detail)],
    }


async def synthesis_failed(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Return raw retrieved facts with a banner; never fabricate an answer."""
    facts = state.get("retrieved_facts") or []
    raw = format_raw_facts(facts)
    failures = state.get("extraction_failures") or []
    reason = (
        state.get("synthesis_error")
        or ("; ".join(failures) if failures else None)
        or "synthesis model call failed"
    )
    if not facts and failures:
        body = (
            f"{SYNTHESIS_FAILED_BANNER} — records exist but the model could not read them reliably. "
            "This is not the same as 'no data'. Please try again."
        )
    elif not facts and state.get("planner_failed"):
        body = (
            f"{SYNTHESIS_FAILED_BANNER} — the model could not plan the lookup. "
            "This is not the same as 'no data'. Please try again."
        )
    else:
        body = f"{SYNTHESIS_FAILED_BANNER} — the final synthesis step did not produce a verified answer."
    if raw:
        body = f"{body}\n\nRetrieved facts:\n{raw}"
    await deps.emitter.emit(
        type="final",
        step="final_synthesis",
        summary=f"{SYNTHESIS_FAILED_BANNER} — returning raw retrieved facts",
        data={"answer_state": "synthesis_failed", "reason": reason, "fact_count": len(facts)},
    )
    return {
        "final_answer": body,
        "answer_state": "synthesis_failed",
        "current_step": "final_synthesis",
        "trace": [trace_entry("synthesis_failed", reason=reason, fact_count=len(facts))],
    }


async def clarify(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Plan invalid; ask the user to narrow the query."""
    plan_error = state.get("plan_error")
    scope_message = state.get("scope_message")
    message = scope_message or CLARIFY_MESSAGE
    await deps.emitter.emit(
        type="final",
        step="identify_resources",
        summary="Clarification needed to narrow the query"
        if not scope_message
        else "Question is outside this assistant's scope",
        data={
            "answer_state": "pending",
            "plan_error": plan_error,
            "scope_category": state.get("scope_category"),
        },
    )
    return {
        "final_answer": message,
        "answer_state": "pending",
        "current_step": "identify_resources",
        "trace": [trace_entry("clarify", plan_error=plan_error)],
    }
