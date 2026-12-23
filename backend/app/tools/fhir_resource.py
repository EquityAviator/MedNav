"""Tool: get_patient_fhir_resource(patient_id, resource_type, code_filter?) (P1-2, FR-4.2).

Applies ``_sort=-date`` and a bounded ``_count``; enforces the 3,000-token
context ceiling in code (strip meta/text.div/extensions, keep most recent).
"""

from __future__ import annotations

from typing import Any

from app.config.defaults import MAX_CONTEXT_TOKENS
from app.fhir.client import bundle_resources, validate_resource_type
from app.fhir.facts import resource_fact
from app.tools.context_budget import (
    DEFAULT_FETCH_COUNT,
    enforce_context_ceiling,
    strip_bulky_fields,
)
from app.tools.registry import ToolSpec

RESOURCE_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "patient_id": {"type": "string", "description": "The FHIR Patient resource id."},
        "resource_type": {
            "type": "string",
            "description": "FHIR resource type such as Observation, Condition, MedicationRequest, Encounter.",
        },
        "code_filter": {
            "anyOf": [{"type": "string"}, {"type": "null"}],
            "description": "Optional clinical code filter (e.g. LOINC code).",
        },
    },
    "required": ["patient_id", "resource_type"],
}

RESOURCE_DESCRIPTION = (
    "Retrieve FHIR resources of one type for a patient, optionally filtered by a clinical code."
)

# Most clinical resource types support ``_sort=-date``. Condition uses
# ``recorded-date`` on HAPI (``-date`` returns HTTP 400 HAPI-1194), and Patient
# does not support a date sort at all, so the sort param is omitted there.
SORT_PARAM_BY_TYPE: dict[str, str] = {
    "Condition": "-recorded-date",
}
# Records code can read are fetched well past the default page: with only the newest 20,
# a long-standing condition or an old highest value looked absent.
FULL_FETCH_COUNT = 200
NO_SORT_TYPES: set[str] = {"Patient"}
# FHIR names the code search differently for some types (``code`` returns HTTP 400 there).
CODE_PARAM_BY_TYPE: dict[str, str] = {"Immunization": "vaccine-code", "Encounter": "type"}


def _has_next_page(bundle: dict[str, Any]) -> bool:
    links = bundle.get("link") if isinstance(bundle, dict) else None
    return any(
        isinstance(link, dict) and link.get("relation") == "next" for link in (links or [])
    )


def sort_param_for(resource_type: str) -> str | None:
    if resource_type in NO_SORT_TYPES:
        return None
    return SORT_PARAM_BY_TYPE.get(resource_type, "-date")


async def get_patient_fhir_resource(
    fhir_client: Any,
    patient_id: str,
    resource_type: str,
    code_filter: str | None = None,
    *,
    max_tokens: int = MAX_CONTEXT_TOKENS,
    fetch_count: int | None = None,
) -> dict[str, Any]:
    """Retrieve, clean, and budget one resource type for a patient.

    The token ceiling applies to records the model must read itself. Records that code
    turns into one-sentence facts are all kept; synthesis caps what the model is shown.
    An unfiltered Observation request stays small: it mixes hundreds of unrelated tests.
    """
    if not isinstance(patient_id, str) or not patient_id.strip():
        raise ValueError("patient_id is required")
    validate_resource_type(resource_type)
    read_all = resource_type != "Observation" or bool(code_filter and code_filter.strip())
    if fetch_count is None:
        fetch_count = FULL_FETCH_COUNT if read_all else DEFAULT_FETCH_COUNT

    if resource_type == "Patient":
        # Patient resources do not support ``patient`` or ``_sort=date`` on
        # HAPI; search by logical id instead.
        params: dict[str, Any] = {"_id": patient_id.strip(), "_count": str(fetch_count)}
    else:
        params = {"patient": patient_id.strip(), "_count": str(fetch_count)}
        sort_param = sort_param_for(resource_type)
        if sort_param:
            params["_sort"] = sort_param
    if isinstance(code_filter, str) and code_filter.strip():
        params[CODE_PARAM_BY_TYPE.get(resource_type, "code")] = code_filter.strip()
    # HAPI omits Bundle.total unless asked; without it a capped page looked complete
    # and the "showing N of M" disclosure never fired (Run A/B defect I-13).
    params["_total"] = "accurate"

    bundle = await fhir_client.search_bundle(resource_type, params=params)
    resources = bundle_resources(bundle)
    has_more = _has_next_page(bundle)
    total = bundle.get("total") if isinstance(bundle.get("total"), int) else len(resources)
    coded: list[dict[str, Any]] = []
    unread: list[dict[str, Any]] = []
    for resource in resources:
        (coded if read_all and resource_fact(resource) else unread).append(resource)
    budgeted = enforce_context_ceiling(unread, total_available=total - len(coded), max_tokens=max_tokens)
    if coded:
        budgeted.resources = [strip_bulky_fields(r) for r in coded] + budgeted.resources
        budgeted.shown_count += len(coded)
        budgeted.total_available += len(coded)

    note: str | None = None
    if budgeted.truncated:
        note = (
            f"Showing the {budgeted.shown_count} most recent of "
            f"{budgeted.total_available} {resource_type} resources."
        )
    elif has_more:
        # Total still unknown, but the server says there is another page.
        budgeted.truncated = True
        note = (
            f"Showing the {budgeted.shown_count} most recent {resource_type} resources; "
            "older ones exist and were not read."
        )

    raw_ids = [
        str(r.get("id"))
        for r in resources
        if isinstance(r, dict) and isinstance(r.get("id"), str)
    ]

    return {
        "resources": budgeted.resources,
        "truncated": budgeted.truncated,
        "total_available": budgeted.total_available,
        "shown_count": budgeted.shown_count,
        "estimated_tokens": budgeted.estimated_tokens,
        "note": note,
        "raw_ids": raw_ids,
    }


def resource_tool_spec(fhir_client: Any, *, max_tokens: int = MAX_CONTEXT_TOKENS) -> ToolSpec:
    """Build a registry ToolSpec bound to a FHIR client."""

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return await get_patient_fhir_resource(
            fhir_client,
            str(arguments.get("patient_id", "")),
            str(arguments.get("resource_type", "")),
            arguments.get("code_filter"),
            max_tokens=max_tokens,
        )

    return ToolSpec(
        name="get_patient_fhir_resource",
        description=RESOURCE_DESCRIPTION,
        parameters=RESOURCE_PARAMETERS,
        handler=handler,
    )
