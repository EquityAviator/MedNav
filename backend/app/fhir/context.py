"""Patient context mapping for the UI patient panel (Priority 2, FR-1.2).

Turns a patient's ``$everything`` bundle into the compact shape used by the
Patient Context panel: demographics, conditions, allergies, medications,
recent encounters, and latest observations (vitals/labs).
"""

from __future__ import annotations

from typing import Any

from app.fhir.mappers import patient_age, patient_display_name, summarize_patient

MAX_CONDITIONS = 12
MAX_ALLERGIES = 8
MAX_MEDICATIONS = 12
MAX_ENCOUNTERS = 5
MAX_VITALS = 4


def _concept_text(concept: Any) -> str:
    """Best display text for a CodeableConcept."""
    if not isinstance(concept, dict):
        return ""
    text = concept.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    coding = concept.get("coding")
    if isinstance(coding, list):
        for entry in coding:
            if not isinstance(entry, dict):
                continue
            display = entry.get("display")
            if isinstance(display, str) and display.strip():
                return display.strip()
            code = entry.get("code")
            if isinstance(code, str) and code.strip():
                return code.strip()
    return ""


def _quantity_text(quantity: Any) -> str:
    if not isinstance(quantity, dict):
        return ""
    value = quantity.get("value")
    unit = quantity.get("unit") or quantity.get("code") or ""
    if value is None:
        return str(unit) if unit else ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value} {unit}".strip()


def _observation_value(resource: dict[str, Any]) -> str:
    for key in ("valueQuantity", "valueCodeableConcept", "valueString", "valueBoolean", "valueInteger"):
        value = resource.get(key)
        if value is None:
            continue
        if key == "valueQuantity":
            text = _quantity_text(value)
        elif key == "valueCodeableConcept":
            text = _concept_text(value)
        else:
            text = str(value)
        if text:
            return text
    components = resource.get("component")
    if isinstance(components, list):
        parts: list[str] = []
        for comp in components[:3]:
            if not isinstance(comp, dict):
                continue
            label = _concept_text(comp.get("code"))
            val = _quantity_text(comp.get("valueQuantity"))
            if label and val:
                parts.append(f"{label} {val}")
        if parts:
            return "; ".join(parts)
    return ""


def _date_part(value: Any) -> str:
    if isinstance(value, str) and len(value) >= 10:
        return value[:10]
    return ""


def _sex(gender: Any) -> str:
    if not isinstance(gender, str) or not gender.strip():
        return "Unknown"
    g = gender.strip().lower()
    mapping = {"female": "Female", "male": "Male", "other": "Other", "unknown": "Unknown"}
    return mapping.get(g, gender.strip().capitalize())


def build_patient_context(resources: list[dict[str, Any]], patient_id: str | None = None) -> dict[str, Any]:
    """Build the Patient Context panel payload from FHIR resources."""
    patient = next(
        (r for r in resources if isinstance(r, dict) and r.get("resourceType") == "Patient"),
        None,
    )
    summary = summarize_patient(patient) if patient else {"id": patient_id, "mrn": None, "name": "Unknown Patient", "gender": None, "birth_date": None, "age": None}

    conditions: list[str] = []
    allergies: list[str] = []
    medications: list[str] = []
    encounters: list[dict[str, str]] = []
    observations: list[tuple[str, str, str]] = []

    for resource in resources:
        if not isinstance(resource, dict):
            continue
        rtype = resource.get("resourceType")
        if rtype == "Condition":
            label = _concept_text(resource.get("code"))
            if label and label not in conditions and len(conditions) < MAX_CONDITIONS:
                conditions.append(label)
        elif rtype == "AllergyIntolerance":
            label = _concept_text(resource.get("code"))
            reactions = resource.get("reaction")
            reaction_text = ""
            if isinstance(reactions, list):
                for reaction in reactions:
                    if not isinstance(reaction, dict):
                        continue
                    manifestations = reaction.get("manifestation")
                    if isinstance(manifestations, list):
                        texts = [_concept_text(m) for m in manifestations if _concept_text(m)]
                        if texts:
                            reaction_text = ", ".join(texts[:2])
                            break
            entry = f"{label} ({reaction_text})" if label and reaction_text else label
            if entry and entry not in allergies and len(allergies) < MAX_ALLERGIES:
                allergies.append(entry)
        elif rtype == "MedicationRequest":
            label = _concept_text(resource.get("medicationCodeableConcept"))
            if label and label not in medications and len(medications) < MAX_MEDICATIONS:
                medications.append(label)
        elif rtype == "Encounter":
            period = resource.get("period")
            date = _date_part(period.get("start")) if isinstance(period, dict) else ""
            if not date:
                actual_period = resource.get("actualPeriod")
                date = _date_part(actual_period.get("start")) if isinstance(actual_period, dict) else ""
            enc_type = ""
            types = resource.get("type")
            if isinstance(types, list):
                for t in types:
                    enc_type = _concept_text(t)
                    if enc_type:
                        break
            if not enc_type:
                enc_class = resource.get("class")
                if isinstance(enc_class, dict):
                    enc_type = str(enc_class.get("display") or enc_class.get("code") or "Encounter")
            reason = ""
            reasons = resource.get("reasonCode")
            if isinstance(reasons, list):
                for r in reasons:
                    reason = _concept_text(r)
                    if reason:
                        break
            encounters.append(
                {
                    "date": date or "—",
                    "type": enc_type or "Encounter",
                    "note": reason or f"Status: {resource.get('status', 'unknown')}",
                }
            )
        elif rtype == "Observation":
            label = _concept_text(resource.get("code"))
            value = _observation_value(resource)
            when = resource.get("effectiveDateTime")
            if not isinstance(when, str) or not when:
                effective_period = resource.get("effectivePeriod")
                when = effective_period.get("start") if isinstance(effective_period, dict) else ""
            if label and value:
                observations.append((str(when or ""), label, value))

    encounters.sort(key=lambda e: e["date"], reverse=True)
    encounters = encounters[:MAX_ENCOUNTERS]

    observations.sort(key=lambda item: item[0], reverse=True)
    vitals: list[dict[str, str]] = []
    seen_labels: set[str] = set()
    for _, label, value in observations:
        if label in seen_labels:
            continue
        seen_labels.add(label)
        vitals.append({"label": label, "value": value})
        if len(vitals) >= MAX_VITALS:
            break

    return {
        "id": summary.get("id") or patient_id,
        "mrn": summary.get("mrn") or (summary.get("id") or patient_id or ""),
        "name": summary.get("name") or patient_display_name(patient or {}),
        "age": patient_age(summary.get("birth_date")),
        "sex": _sex(summary.get("gender")),
        "gender": summary.get("gender"),
        "birth_date": summary.get("birth_date"),
        "conditions": conditions,
        "allergies": allergies,
        "medications": medications,
        "lastEncounters": encounters,
        "vitals": vitals,
        "resource_types": {
            rtype: sum(1 for r in resources if isinstance(r, dict) and r.get("resourceType") == rtype)
            for rtype in sorted({r.get("resourceType") for r in resources if isinstance(r, dict) and r.get("resourceType")})
        },
    }
