"""Discovery nodes: manifest tool call + execution (P1-4)."""

from __future__ import annotations

from typing import Any

from app.agent.deps import AgentDeps, trace_entry
from app.agent.guards import screen_question
from app.agent.state import AgentState
from app.fhir.errors import FHIRError
from app.tools.manifest import get_patient_data_manifest


async def generate_manifest_tool_call(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Emit the controlled get_patient_data_manifest tool call."""
    patient_id = state["patient_id"]
    arguments = {"patient_id": patient_id}
    await deps.emitter.emit(
        type="step_start",
        step="manifest",
        direction="model_to_fhir",
        summary=f"Requesting the patient data manifest for {patient_id}",
        data={"tool": "get_patient_data_manifest", "arguments": arguments},
    )
    return {
        "current_step": "manifest",
        "trace": [trace_entry("generate_manifest_tool_call", tool="get_patient_data_manifest")],
    }


async def execute_manifest_tool(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Run the manifest tool; record manifest or manifest_error (source_unavailable)."""
    patient_id = state["patient_id"]
    try:
        manifest = await get_patient_data_manifest(deps.fhir, patient_id)
    except (FHIRError, ValueError) as exc:
        message = f"{type(exc).__name__}: {exc}"
        await deps.emitter.emit(
            type="error",
            step="manifest",
            direction="fhir_to_model",
            summary="Patient data manifest could not be retrieved",
            data={"error": message},
        )
        return {
            "manifest": None,
            "manifest_error": message,
            "current_step": "manifest",
            "trace": [trace_entry("execute_manifest_tool", ok=False, error=type(exc).__name__)],
        }

    resource_types = manifest.get("resource_types", {})
    await deps.emitter.emit(
        type="step_complete",
        step="manifest",
        direction="fhir_to_model",
        summary=(
            f"Manifest retrieved: {manifest.get('total_resources', 0)} resources "
            f"across {len(resource_types)} resource types"
        ),
        data={
            "resource_types": resource_types,
            "total_resources": manifest.get("total_resources", 0),
        },
    )
    return {
        "manifest": manifest,
        "manifest_error": None,
        "current_step": "manifest",
        "trace": [trace_entry("execute_manifest_tool", ok=True, total_resources=manifest.get("total_resources", 0))],
    }


async def screen_scope(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Deterministic scope/safety screen (no model call). Blocks other-patient,
    write, advice, injection and too-vague questions before any LLM cost."""
    demographics = (state.get("manifest") or {}).get("demographics")
    decision = screen_question(state["question"], state["patient_id"], demographics)
    if decision is None:
        return {"trace": [trace_entry("screen_scope", allowed=True)]}
    return {
        "scope_category": decision.category,
        "scope_message": decision.message,
        "plan_error": f"scope:{decision.category}",
        "trace": [trace_entry("screen_scope", allowed=False, category=decision.category)],
    }


def route_after_screen(state: AgentState) -> str:
    return "clarify" if state.get("scope_category") else "identify_relevant_resource_types"
