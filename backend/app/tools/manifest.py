"""Tool: get_patient_data_manifest(patient_id) (P1-1, FR-4.1).

Returns available FHIR resource types, counts, representative clinical codes,
and patient demographics. Runs against the configured local FHIR server.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.fhir.mappers import summarize_patient
from app.tools.registry import ToolSpec

# Every distinct code of a long synthetic chart fits (the largest had 76 of one type).
# At 25, tests that appear later in the chart were invisible to the planner.
MAX_CODES_PER_TYPE = 150
MAX_NAME_CHARS = 60

_CODE_RESOURCE_TYPES = {
    "Observation",
    "Condition",
    "MedicationRequest",
    "AllergyIntolerance",
    "Procedure",
    "DiagnosticReport",
    "Immunization",
}

MANIFEST_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "patient_id": {"type": "string", "description": "The FHIR Patient resource id."}
    },
    "required": ["patient_id"],
}

MANIFEST_DESCRIPTION = "Return the FHIR resource types and clinical codes available for a patient."


def _extract_codes(resource: dict[str, Any]) -> dict[str, str]:
    """Code -> name for the main clinical concept(s) of a resource (name may be empty)."""
    candidates: list[Any] = []
    resource_type = resource.get("resourceType")
    if resource_type == "MedicationRequest":
        candidates.append(resource.get("medicationCodeableConcept"))
    elif resource_type == "Immunization":
        candidates.append(resource.get("vaccineCode"))
    else:
        candidates.append(resource.get("code"))
        if resource_type == "DiagnosticReport":
            candidates.append(resource.get("conclusionCode"))
    codes: dict[str, str] = {}
    for concept in candidates:
        if not isinstance(concept, dict):
            continue
        coding = concept.get("coding")
        if isinstance(coding, list):
            for entry in coding:
                if isinstance(entry, dict):
                    code = entry.get("code")
                    if isinstance(code, str) and code.strip() and code not in codes:
                        name = entry.get("display") or concept.get("text")
                        codes[code.strip()] = name.strip()[:MAX_NAME_CHARS] if isinstance(name, str) else ""
    return codes


def build_manifest(resources: list[dict[str, Any]], patient_id: str) -> dict[str, Any]:
    """Aggregate a patient's resources into a compact manifest."""
    counts: Counter[str] = Counter()
    names: dict[str, dict[str, str]] = {}
    patient: dict[str, Any] | None = None

    for resource in resources:
        if not isinstance(resource, dict):
            continue
        resource_type = resource.get("resourceType")
        if not isinstance(resource_type, str) or not resource_type:
            continue
        counts[resource_type] += 1
        if resource_type == "Patient" and patient is None:
            patient = resource
        if resource_type in _CODE_RESOURCE_TYPES:
            bucket = names.setdefault(resource_type, {})
            for code, name in _extract_codes(resource).items():
                if code in bucket:
                    bucket[code] = bucket[code] or name
                elif len(bucket) < MAX_CODES_PER_TYPE:
                    bucket[code] = name

    demographics = summarize_patient(patient) if patient else {"id": patient_id}
    return {
        "patient_id": patient_id,
        "demographics": demographics,
        "resource_types": dict(counts),
        "codes": {k: list(v) for k, v in names.items() if v},
        "code_names": {k: v for k, v in names.items() if v},
        "total_resources": sum(counts.values()),
    }


async def get_patient_data_manifest(fhir_client: Any, patient_id: str) -> dict[str, Any]:
    """Fetch patient resources and return the manifest."""
    if not isinstance(patient_id, str) or not patient_id.strip():
        raise ValueError("patient_id is required")
    resources = await fhir_client.get_patient_everything(patient_id.strip())
    return build_manifest(resources, patient_id.strip())


def manifest_tool_spec(fhir_client: Any) -> ToolSpec:
    """Build a registry ToolSpec bound to a FHIR client."""

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return await get_patient_data_manifest(fhir_client, str(arguments.get("patient_id", "")))

    return ToolSpec(
        name="get_patient_data_manifest",
        description=MANIFEST_DESCRIPTION,
        parameters=MANIFEST_PARAMETERS,
        handler=handler,
    )
