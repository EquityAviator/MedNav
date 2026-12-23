"""Planning nodes: identify relevant resource types + deterministic validation (P1-5)."""

from __future__ import annotations

import json
from typing import Any

from app.agent.deps import AgentDeps, trace_entry
from app.agent.llm_calls import call_json_fast, call_tool_resilient
from app.agent.router import route_question
from app.agent.state import AgentState, PlanItem

PLAN_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "submit_plan",
        "description": "Submit the ordered list of FHIR resource types to retrieve for the question.",
        "parameters": {
            "type": "object",
            "properties": {
                "plan": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "resource_type": {
                                "type": "string",
                                "description": "A FHIR resource type present in the manifest (e.g. Observation, Condition, MedicationRequest, Encounter).",
                            },
                            "filter_code": {
                                "anyOf": [{"type": "string"}, {"type": "null"}],
                                "description": "Optional clinical code filter (e.g. LOINC code).",
                            },
                            "rationale": {
                                "type": "string",
                                "description": "Short reason this resource type helps answer the question.",
                            },
                        },
                        "required": ["resource_type", "rationale"],
                    },
                }
            },
            "required": ["plan"],
        },
    },
}


# Short planner prompt for the fast path (pre-filled JSON, no reasoning pass).
# The broad-question rule fixes the main quality loss measured without reasoning
# ("which resources were used" picked only Patient).
FAST_PLANNER_PROMPT = (
    "You choose which FHIR resource types to retrieve for a clinician's question about one "
    "patient. Use only types listed in the manifest. A specific question needs one type; a "
    "broad question (summary, overview, 'which records or resources', everything about the "
    "patient) needs every clinical type in the manifest. Set filter_code only to a manifest "
    "code for exactly the item the question names; never use the code of a different "
    "condition, drug or test. If unsure, use null."
)


def _parse_plan_arguments(arguments: Any) -> list[PlanItem]:
    raw_plan = arguments.get("plan") if isinstance(arguments, dict) else None
    if not isinstance(raw_plan, list):
        return []
    items: list[PlanItem] = []
    for entry in raw_plan:
        if not isinstance(entry, dict):
            continue
        resource_type = entry.get("resource_type")
        if not isinstance(resource_type, str) or not resource_type.strip():
            continue
        code = entry.get("filter_code")
        code = code.strip() if isinstance(code, str) and code.strip() else None
        rationale = entry.get("rationale")
        rationale = rationale.strip() if isinstance(rationale, str) else ""
        items.append(
            {
                "resource_type": resource_type.strip(),
                "filter_code": code,
                "rationale": rationale,
            }
        )
    return items


async def identify_relevant_resource_types(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Planner: ask the model to select resource types from the manifest."""
    manifest = state.get("manifest") or {}
    await deps.emitter.emit(
        type="step_start",
        step="identify_resources",
        direction="model_to_fhir",
        summary="Identifying the FHIR resource types relevant to the question",
        data={"available_types": manifest.get("resource_types", {})},
    )

    # Recognised questions are planned in code: no model call (roadmap L3).
    routed = route_question(state["question"], manifest)
    if routed:
        await deps.emitter.emit(
            type="step_complete",
            step="identify_resources",
            direction="model_to_fhir",
            summary=f"Router planned {len(routed)} resource type(s) without a model call",
            data={"plan": routed, "method": "router"},
        )
        return {
            "plan": routed,
            "plan_source": "router",
            "planner_failed": False,
            "current_step": "identify_resources",
            "trace": [trace_entry("identify_relevant_resource_types", plan_size=len(routed), method="router")],
        }

    manifest_context = {
        "resource_types": manifest.get("resource_types", {}),
        # Codes with their names: a bare "18262-6" tells the model nothing, and it then
        # picked whichever code came first (body temperature for an LDL question).
        "codes": manifest.get("code_names") or manifest.get("codes", {}),
    }
    messages = [
        {
            "role": "system",
            "content": (
                "You are a clinical EHR navigation planner. Choose only FHIR resource types "
                "that are present in the patient manifest and relevant to the question. "
                "Prefer the smallest sufficient set (usually 1-4 types). Use filter_code only "
                "when a specific clinical code is clearly indicated."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Question: {state['question']}\n"
                f"Manifest: {json.dumps(manifest_context, separators=(',', ':'), ensure_ascii=False)}"
            ),
        },
    ]

    parse_errors: list[str] = []
    plan: list[PlanItem] = []
    backend = state.get("backend", "")
    backend_model = state.get("backend_model", "")
    method = "model"
    fast_messages = [
        {"role": "system", "content": FAST_PLANNER_PROMPT},
        messages[1],
    ]
    fast_plan, fast_result, notes = await call_json_fast(
        deps.llm, fast_messages, "plan",
        '{"plan":[{"resource_type":"Condition","filter_code":null}]}',
        prefill='{"plan":[',
        stop=["]}", "\n\n\n", "<tool_call|>"],
    )
    parse_errors.extend(notes)
    if fast_result is not None:
        deps.emitter.set_backend(fast_result.backend, fast_result.backend_model)
        backend, backend_model = fast_result.backend, fast_result.backend_model
    if isinstance(fast_plan, list) and _parse_plan_arguments({"plan": fast_plan}):
        plan = _parse_plan_arguments({"plan": fast_plan})
        planner_failed = False
        method = "fast_json"
    else:
        outcome = await call_tool_resilient(deps.llm, messages, [PLAN_TOOL], "submit_plan")
        parse_errors.extend(outcome.parse_errors)
        planner_failed = not outcome.ok
        if outcome.result is not None:
            deps.emitter.set_backend(outcome.result.backend, outcome.result.backend_model)
            backend = outcome.result.backend
            backend_model = outcome.result.backend_model
        if outcome.ok:
            plan = _parse_plan_arguments(outcome.tool_call.arguments)
        else:
            parse_errors.append(f"planner produced no usable plan after {outcome.attempts} attempt(s)")

    await deps.emitter.emit(
        type="step_complete",
        step="identify_resources",
        direction="model_to_fhir",
        summary=f"Planner selected {len(plan)} resource type(s)",
        data={"plan": plan, "parse_errors": parse_errors},
    )
    return {
        "plan": plan,
        "plan_source": "model",
        "planner_failed": planner_failed,
        "parse_errors": parse_errors,
        "current_step": "identify_resources",
        "backend": backend,
        "backend_model": backend_model,
        "trace": [trace_entry("identify_relevant_resource_types", plan_size=len(plan), method=method)],
    }


def _known_codes(code: str | None, resource_type: str, manifest: dict[str, Any]) -> str | None:
    """The part of a model-chosen filter that this patient's records contain, or None.

    A filter that matches nothing would read as "no such record", so it is dropped and
    all records of the type are read instead.
    """
    codes = manifest.get("codes") if isinstance(manifest.get("codes"), dict) else {}
    known = set(codes.get(resource_type) or [])
    kept = [c for c in (part.strip() for part in (code or "").split(",")) if c in known]
    return ",".join(kept) or None


async def validate_plan(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Deterministic, non-LLM validation of the plan against the manifest."""
    manifest = state.get("manifest") or {}
    available = manifest.get("resource_types", {}) if isinstance(manifest.get("resource_types"), dict) else {}
    raw_plan = state.get("plan") or []

    cleaned: list[PlanItem] = []
    seen: set[tuple[str, str | None]] = set()
    invalid_types: list[str] = []
    for item in raw_plan:
        resource_type = item.get("resource_type")
        if not isinstance(resource_type, str) or int(available.get(resource_type, 0) or 0) <= 0:
            invalid_types.append(str(resource_type))
            continue
        code = item.get("filter_code")
        if state.get("plan_source") == "model":
            code = _known_codes(code, resource_type, manifest)
        key = (resource_type, code)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(
            {
                "resource_type": resource_type,
                "filter_code": code,
                "rationale": str(item.get("rationale", "")),
            }
        )

    plan_error: str | None = None
    absent_notes: list[str] = []
    if state.get("plan_source") == "router" and invalid_types:
        # The router names what the question asks for. A type the patient has no
        # records of is an answer ("none recorded"), not an invalid plan.
        absent_notes = [f"No {t} records exist for this patient." for t in sorted(set(invalid_types))]
        invalid_types = []
    if not raw_plan:
        plan_valid = False
        plan_error = "The planner returned no plan."
    elif invalid_types:
        plan_valid = False
        plan_error = "Plan references unavailable resource types: " + ", ".join(sorted(set(invalid_types)))
    elif not cleaned:
        plan_valid = False
        plan_error = "The plan is empty after validation."
        if absent_notes:
            plan_error = "No records of the requested type exist for this patient."
    else:
        plan_valid = True

    await deps.emitter.emit(
        type="step_complete",
        step="identify_resources",
        summary=(
            f"Plan validated with {len(cleaned)} resource type(s)"
            if plan_valid
            else "Plan rejected — clarification required"
        ),
        data={"plan": cleaned, "plan_valid": plan_valid, "plan_error": plan_error},
    )
    result: dict[str, Any] = {
        "plan": cleaned,
        "plan_valid": plan_valid,
        "plan_error": plan_error,
        "current_index": 0,
        "current_step": "identify_resources",
        "trace": [trace_entry("validate_plan", plan_valid=plan_valid, plan_size=len(cleaned))],
    }
    if not plan_valid and state.get("planner_failed") and not raw_plan:
        result["synthesis_error"] = "The model did not return a usable retrieval plan."
    if absent_notes:
        result["truncation_notes"] = absent_notes
        result["no_records_of_type"] = not cleaned
    return result


def route_after_validate_plan(state: AgentState) -> str:
    if state.get("plan_valid"):
        return "generate_resource_tool_call"
    if state.get("no_records_of_type"):
        return "no_data"
    # A model failure is not an ambiguous question: never ask the user to rephrase for it.
    if state.get("planner_failed") and not (state.get("plan") or []):
        return "synthesis_failed"
    return "clarify"
