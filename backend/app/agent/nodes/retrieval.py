"""Retrieval + intermediate fact summarization nodes (P1-6)."""

from __future__ import annotations

import json
from typing import Any

from app.agent.deps import AgentDeps, trace_entry
from app.agent.llm_calls import call_tool_resilient
from app.agent.state import AgentState, Fact
from app.fhir.errors import FHIRError
from app.fhir.facts import resource_data, resource_fact
from app.tools.context_budget import estimate_tokens
from app.tools.fhir_resource import get_patient_fhir_resource

SUMMARY_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "submit_facts",
        "description": "Submit clinical facts extracted strictly from the provided FHIR resources.",
        "parameters": {
            "type": "object",
            "properties": {
                "facts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "fact": {
                                "type": "string",
                                "description": "One clinical fact, one sentence, grounded only in the provided resources.",
                            },
                            "source_id": {
                                "type": "string",
                                "description": "The id of the FHIR resource this fact comes from.",
                            },
                            "source_type": {
                                "type": "string",
                                "description": "The resourceType of that resource.",
                            },
                        },
                        "required": ["fact", "source_id", "source_type"],
                    },
                }
            },
            "required": ["facts"],
        },
    },
}


def _current_item(state: AgentState) -> dict[str, Any] | None:
    plan = state.get("plan") or []
    index = int(state.get("current_index", 0))
    if 0 <= index < len(plan):
        return plan[index]
    return None


async def generate_resource_tool_call(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Emit the controlled get_patient_fhir_resource call for the current plan item."""
    item = _current_item(state)
    if item is None:
        return {"trace": [trace_entry("generate_resource_tool_call", skipped=True)]}
    arguments: dict[str, Any] = {
        "patient_id": state["patient_id"],
        "resource_type": item["resource_type"],
    }
    if item.get("filter_code"):
        arguments["code_filter"] = item["filter_code"]
    await deps.emitter.emit(
        type="step_start",
        step="retrieve_resource",
        direction="model_to_fhir",
        summary=(
            f"Requesting {item['resource_type']} resources for patient {state['patient_id']}"
            + (f" (code {item['filter_code']})" if item.get("filter_code") else "")
        ),
        data={
            "tool": "get_patient_fhir_resource",
            "arguments": arguments,
            "plan_index": int(state.get("current_index", 0)),
        },
    )
    return {
        "current_step": "retrieve_resource",
        "trace": [trace_entry("generate_resource_tool_call", resource_type=item["resource_type"])],
    }


async def execute_resource_tool(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Run the retrieval tool; on error record a retrieval gap and continue."""
    item = _current_item(state)
    if item is None:
        return {"current_bundle": [], "current_truncated": False, "current_note": None,
                "trace": [trace_entry("execute_resource_tool", skipped=True)]}
    resource_type = item["resource_type"]
    index = int(state.get("current_index", 0))
    try:
        result = await get_patient_fhir_resource(
            deps.fhir,
            state["patient_id"],
            resource_type,
            item.get("filter_code"),
            max_tokens=deps.max_context_tokens,
        )
    except (FHIRError, ValueError) as exc:
        gap = f"{resource_type}: retrieval failed ({type(exc).__name__})"
        await deps.emitter.emit(
            type="error",
            step="retrieve_resource",
            direction="fhir_to_model",
            summary=f"Retrieval failed for {resource_type}",
            data={"error": f"{type(exc).__name__}: {exc}", "resource_type": resource_type},
        )
        return {
            "current_bundle": [],
            "current_truncated": False,
            "current_note": None,
            "retrieval_gaps": [gap],
            "current_step": "retrieve_resource",
            "trace": [trace_entry("execute_resource_tool", ok=False, resource_type=resource_type)],
        }

    resources = result["resources"]
    note = result["note"]
    sources: list[dict[str, Any]] = []
    for resource in resources:
        resource_id = resource.get("id")
        if isinstance(resource_id, str) and resource_id:
            rtype = resource.get("resourceType", resource_type)
            sources.append(
                {
                    "resource_type": rtype,
                    "resource_id": resource_id,
                    "label": f"{rtype}/{resource_id}",
                }
            )

    updates: dict[str, Any] = {
        "current_bundle": resources,
        "current_truncated": bool(result["truncated"]),
        "current_note": note,
        "raw_resource_ids": result["raw_ids"],
        "sources": sources,
        "current_step": "retrieve_resource",
        "trace": [
            trace_entry(
                "execute_resource_tool",
                ok=True,
                resource_type=resource_type,
                shown=result["shown_count"],
                total=result["total_available"],
                truncated=bool(result["truncated"]),
                estimated_tokens=result["estimated_tokens"],
            )
        ],
    }
    if note:
        updates["truncation_notes"] = [note]

    await deps.emitter.emit(
        type="step_complete",
        step="retrieve_resource",
        direction="fhir_to_model",
        summary=(
            f"Retrieved {result['shown_count']} of {result['total_available']} "
            f"{resource_type} resources"
        ),
        data={
            "resource_type": resource_type,
            "plan_index": index,
            "shown": result["shown_count"],
            "total": result["total_available"],
            "truncated": bool(result["truncated"]),
            "estimated_tokens": result["estimated_tokens"],
        },
    )
    return updates


async def summarize_retrieved_facts(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Extract Facts from ONLY the bundle just retrieved (context already <= ceiling)."""
    item = _current_item(state)
    if item is None:
        return {"trace": [trace_entry("summarize_retrieved_facts", skipped=True)]}
    resource_type = item["resource_type"]
    bundle = state.get("current_bundle") or []
    if not bundle:
        await deps.emitter.emit(
            type="step_complete",
            step="summarize_facts",
            summary=f"No {resource_type} resources to summarize",
            data={"resource_type": resource_type, "fact_count": 0},
        )
        return {
            "current_step": "summarize_facts",
            "trace": [trace_entry("summarize_retrieved_facts", resource_type=resource_type, fact_count=0, skipped=True)],
        }

    truncated = bool(state.get("current_truncated", False))

    # Typed resources are read in code (exact, no model call). Only resources the
    # mapper cannot read (narrative or unmapped types) go to the model.
    coded_facts: list[Fact] = []
    narrative: list[dict[str, Any]] = []
    for resource in bundle:
        sentence = resource_fact(resource) if isinstance(resource, dict) else None
        if sentence and resource.get("id"):
            coded_facts.append(
                {
                    "fact": sentence,
                    "source_id": str(resource["id"]),
                    "source_type": str(resource.get("resourceType", resource_type)),
                    "provenance": "record",
                    "truncated": truncated,
                    "extraction": "code",
                    "data": resource_data(resource),
                }
            )
        elif isinstance(resource, dict):
            narrative.append(resource)

    if not narrative:
        await deps.emitter.emit(
            type="step_complete",
            step="summarize_facts",
            summary=f"Read {len(coded_facts)} fact(s) from {resource_type} directly (no model call)",
            data={"resource_type": resource_type, "fact_count": len(coded_facts),
                  "truncated": truncated, "method": "deterministic"},
        )
        return {
            "retrieved_facts": coded_facts,
            "current_step": "summarize_facts",
            "trace": [trace_entry("summarize_retrieved_facts", resource_type=resource_type,
                                  fact_count=len(coded_facts), method="deterministic")],
        }
    bundle = narrative

    await deps.emitter.emit(
        type="step_start",
        step="summarize_facts",
        direction="fhir_to_model",
        summary=f"Extracting clinical facts from {len(bundle)} {resource_type} resource(s)",
        data={
            "resource_type": resource_type,
            "resource_count": len(bundle),
            "estimated_tokens": estimate_tokens(bundle),
        },
    )

    bundle_json = json.dumps(bundle, separators=(",", ":"), ensure_ascii=False)
    messages = [
        {
            "role": "system",
            "content": (
                "You are a clinical EHR fact extractor. Extract only facts explicitly present "
                "in the provided FHIR resources. Do not infer or add information. Return one "
                "short sentence per fact with the exact source resource id and type. Include "
                "clinical codes (LOINC/SNOMED/RxNorm) verbatim in a fact when the question "
                "asks for a code or the resource's code.coding contains one. If nothing "
                "relevant to the question is present, return an empty facts list."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Question: {state['question']}\n"
                f"Resource type: {resource_type}\n"
                f"FHIR resources (JSON):\n{bundle_json}"
            ),
        },
    ]

    outcome = await call_tool_resilient(deps.llm, messages, [SUMMARY_TOOL], "submit_facts")
    parse_errors: list[str] = list(outcome.parse_errors)
    if not outcome.ok:
        failure = f"{resource_type}: fact extraction failed ({outcome.error})"
        parse_errors.append(f"summarize {resource_type}: {outcome.error}")
        await deps.emitter.emit(
            type="error",
            step="summarize_facts",
            summary=f"Fact extraction failed for {resource_type}",
            data={"error": outcome.error, "resource_type": resource_type, "attempts": outcome.attempts},
        )
        return {
            "retrieved_facts": coded_facts,
            "parse_errors": parse_errors,
            "retrieval_gaps": [failure],
            "extraction_failures": [failure],
            "truncation_notes": [
                f"{resource_type} records could not be processed by the model, so this answer may be incomplete."
            ],
            "current_step": "summarize_facts",
            "trace": [trace_entry("summarize_retrieved_facts", resource_type=resource_type, ok=False)],
        }

    result = outcome.result
    deps.emitter.set_backend(result.backend, result.backend_model)
    raw_facts: Any = outcome.tool_call.arguments.get("facts")
    if not isinstance(raw_facts, list):
        parse_errors.append(f"summarize {resource_type}: facts field was not a list")
        raw_facts = []

    id_map = {
        str(resource.get("id")): str(resource.get("resourceType", resource_type))
        for resource in bundle
        if isinstance(resource, dict) and resource.get("id")
    }
    facts: list[Fact] = list(coded_facts)
    dropped = 0
    for raw in raw_facts:
        if not isinstance(raw, dict):
            dropped += 1
            continue
        text = raw.get("fact")
        text = text.strip() if isinstance(text, str) else ""
        source_id = raw.get("source_id")
        source_id = source_id.strip() if isinstance(source_id, str) else ""
        if not text or not source_id or source_id not in id_map:
            dropped += 1
            continue
        facts.append(
            {
                "fact": text,
                "source_id": source_id,
                "source_type": id_map[source_id],
                "provenance": "record",
                "truncated": truncated,
            }
        )
    if dropped:
        parse_errors.append(f"summarize {resource_type}: dropped {dropped} fact(s) with missing or unknown source_id")

    await deps.emitter.emit(
        type="step_complete",
        step="summarize_facts",
        summary=f"Extracted {len(facts)} fact(s) from {resource_type}",
        data={
            "resource_type": resource_type,
            "fact_count": len(facts),
            "truncated": truncated,
        },
    )
    return {
        "retrieved_facts": facts,
        "parse_errors": parse_errors,
        "current_step": "summarize_facts",
        "backend": result.backend,
        "backend_model": result.backend_model,
        "trace": [trace_entry("summarize_retrieved_facts", resource_type=resource_type, fact_count=len(facts))],
    }


async def advance_or_synthesize(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Increment the plan index; conditional routing decides the next node."""
    next_index = int(state.get("current_index", 0)) + 1
    return {
        "current_index": next_index,
        "trace": [trace_entry("advance_or_synthesize", next_index=next_index)],
    }


def route_after_advance(state: AgentState) -> str:
    plan = state.get("plan") or []
    index = int(state.get("current_index", 0))
    if index < len(plan):
        return "generate_resource_tool_call"
    if state.get("retrieved_facts"):
        return "final_synthesis"
    # Empty because the model failed is NOT "no data": surface it honestly.
    if state.get("extraction_failures"):
        return "synthesis_failed"
    gaps = state.get("retrieval_gaps") or []
    if plan and gaps and len(gaps) >= len(plan):
        return "source_unavailable"
    return "no_data"
