"""Deterministic fact extraction for typed FHIR resources (roadmap P0, L1).

Structured resources (Observation, Condition, MedicationRequest, ...) already
carry typed values, codes, dates and statuses. Reading them in code is exact
and costs no model call; the LLM extractor is kept only for resources whose
content is narrative (for example DocumentReference) or of a type not mapped
here.

Each mapped resource yields exactly one fact sentence that keeps the values,
units, dates, codes and status words verbatim, so the claims verifier can check
a synthesized claim against it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.fhir.context import _concept_text, _observation_value, _quantity_text
from app.fhir.mappers import patient_display_name, patient_mrn

_SYSTEM_LABELS = (
    ("loinc", "LOINC"),
    ("snomed", "SNOMED"),
    ("rxnorm", "RxNorm"),
    ("cvx", "CVX"),
    ("icd-10", "ICD-10"),
    ("icd10", "ICD-10"),
)


def _date(value: Any) -> str:
    return value[:10] if isinstance(value, str) and len(value) >= 10 else ""


def _code_label(concept: Any) -> str:
    """"LOINC 4548-4" for the first coding with a code, else ""."""
    if not isinstance(concept, dict):
        return ""
    for coding in concept.get("coding") or []:
        if not isinstance(coding, dict) or not coding.get("code"):
            continue
        system = str(coding.get("system") or "").lower()
        label = next((name for key, name in _SYSTEM_LABELS if key in system), "code")
        return f"{label} {coding['code']}"
    return ""


def _status(concept_or_str: Any) -> str:
    if isinstance(concept_or_str, str):
        return concept_or_str
    if isinstance(concept_or_str, dict):
        for coding in concept_or_str.get("coding") or []:
            if isinstance(coding, dict) and coding.get("code"):
                return str(coding["code"])
        return _concept_text(concept_or_str)
    return ""


def _named(concept: Any) -> str:
    name = _concept_text(concept)
    code = _code_label(concept)
    if name and code and code.split(" ", 1)[1] != name:
        return f"{name} ({code})"
    return name or code


def _join(parts: list[str]) -> str:
    text = "; ".join(p for p in parts if p)
    return f"{text}." if text else ""


def _effective_date(resource: dict[str, Any]) -> str:
    for key in ("effectiveDateTime", "issued", "effectiveInstant"):
        if resource.get(key):
            return _date(resource[key])
    period = resource.get("effectivePeriod")
    if isinstance(period, dict):
        return _date(period.get("start"))
    return ""


def _observation(r: dict[str, Any]) -> str | None:
    name = _named(r.get("code"))
    value = _observation_value(r)
    if not name or not value:
        return None  # nothing typed to read: let the model look at it
    head = f"{name} was {value}"
    when = _effective_date(r)
    if when:
        head += f" on {when}"
    parts = [head]
    interp = [_concept_text(i) for i in r.get("interpretation") or []]
    interp = [i for i in interp if i]
    if interp:
        parts.append("interpretation " + ", ".join(interp))
    ranges = r.get("referenceRange") or []
    if ranges and isinstance(ranges[0], dict):
        low, high = _quantity_text(ranges[0].get("low")), _quantity_text(ranges[0].get("high"))
        if low or high:
            parts.append(f"reference range {low or '?'} to {high or '?'}")
    if r.get("status"):
        parts.append(f"status {r['status']}")
    return _join(parts)


def _condition(r: dict[str, Any]) -> str | None:
    name = _named(r.get("code"))
    if not name:
        return None
    parts = [f"Condition {name}"]
    if _status(r.get("clinicalStatus")):
        parts.append(f"clinical status {_status(r.get('clinicalStatus'))}")
    if _status(r.get("verificationStatus")):
        parts.append(f"verification {_status(r.get('verificationStatus'))}")
    if _date(r.get("onsetDateTime")):
        parts.append(f"onset {_date(r.get('onsetDateTime'))}")
    if _date(r.get("abatementDateTime")):
        parts.append(f"abated {_date(r.get('abatementDateTime'))}")
    if _date(r.get("recordedDate")):
        parts.append(f"recorded {_date(r.get('recordedDate'))}")
    return _join(parts)


def _medication_name(r: dict[str, Any]) -> str:
    concept = r.get("medicationCodeableConcept")
    if concept:
        return _named(concept)
    ref = r.get("medicationReference")
    if isinstance(ref, dict):
        return str(ref.get("display") or "")
    return ""


def _dosage(r: dict[str, Any], key: str) -> str:
    for dose in r.get(key) or []:
        if isinstance(dose, dict) and isinstance(dose.get("text"), str) and dose["text"].strip():
            return dose["text"].strip()
    return ""


def _medication_request(r: dict[str, Any]) -> str | None:
    name = _medication_name(r)
    if not name:
        return None
    parts = [f"Medication {name}"]
    if r.get("status"):
        parts.append(f"status {r['status']}")
    if r.get("intent"):
        parts.append(f"intent {r['intent']}")
    if _date(r.get("authoredOn")):
        parts.append(f"authored {_date(r.get('authoredOn'))}")
    dosage = _dosage(r, "dosageInstruction")
    if dosage:
        parts.append(f"dosage {dosage}")
    return _join(parts)


def _medication_statement(r: dict[str, Any]) -> str | None:
    name = _medication_name(r)
    if not name:
        return None
    parts = [f"Medication {name}"]
    if r.get("status"):
        parts.append(f"status {r['status']}")
    when = _date(r.get("effectiveDateTime")) or _date((r.get("effectivePeriod") or {}).get("start"))
    if when:
        parts.append(f"effective {when}")
    dosage = _dosage(r, "dosage")
    if dosage:
        parts.append(f"dosage {dosage}")
    return _join(parts)


def _allergy(r: dict[str, Any]) -> str | None:
    name = _named(r.get("code"))
    if not name:
        return None
    parts = [f"Allergy or intolerance to {name}"]
    if _status(r.get("clinicalStatus")):
        parts.append(f"clinical status {_status(r.get('clinicalStatus'))}")
    if r.get("criticality"):
        parts.append(f"criticality {r['criticality']}")
    reactions: list[str] = []
    for reaction in r.get("reaction") or []:
        if not isinstance(reaction, dict):
            continue
        for manifestation in reaction.get("manifestation") or []:
            text = _concept_text(manifestation)
            if text:
                reactions.append(text)
        if reaction.get("severity"):
            reactions.append(f"severity {reaction['severity']}")
    if reactions:
        parts.append("reaction " + ", ".join(reactions))
    if _date(r.get("recordedDate")):
        parts.append(f"recorded {_date(r.get('recordedDate'))}")
    return _join(parts)


def _immunization(r: dict[str, Any]) -> str | None:
    name = _named(r.get("vaccineCode"))
    if not name:
        return None
    parts = [f"Immunization {name}"]
    if _date(r.get("occurrenceDateTime")):
        parts.append(f"given {_date(r.get('occurrenceDateTime'))}")
    if r.get("status"):
        parts.append(f"status {r['status']}")
    return _join(parts)


def _encounter(r: dict[str, Any]) -> str | None:
    types = [_named(t) for t in r.get("type") or []]
    types = [t for t in types if t]
    klass = r.get("class")
    class_code = klass.get("code") if isinstance(klass, dict) else ""
    label = types[0] if types else (f"class {class_code}" if class_code else "")
    if not label:
        return None
    parts = [f"Encounter {label}"]
    if class_code and types:
        parts.append(f"class {class_code}")
    period = r.get("period") if isinstance(r.get("period"), dict) else {}
    if _date(period.get("start")):
        span = f"from {_date(period.get('start'))}"
        if _date(period.get("end")):
            span += f" to {_date(period.get('end'))}"
        parts.append(span)
    reasons = [_concept_text(c) for c in r.get("reasonCode") or []]
    reasons = [x for x in reasons if x]
    if reasons:
        parts.append("reason " + ", ".join(reasons))
    if r.get("status"):
        parts.append(f"status {r['status']}")
    return _join(parts)


def _procedure(r: dict[str, Any]) -> str | None:
    name = _named(r.get("code"))
    if not name:
        return None
    parts = [f"Procedure {name}"]
    when = _date(r.get("performedDateTime")) or _date((r.get("performedPeriod") or {}).get("start"))
    if when:
        parts.append(f"performed {when}")
    if r.get("status"):
        parts.append(f"status {r['status']}")
    return _join(parts)


def _diagnostic_report(r: dict[str, Any]) -> str | None:
    name = _named(r.get("code"))
    if not name:
        return None
    parts = [f"Diagnostic report {name}"]
    when = _effective_date(r)
    if when:
        parts.append(f"dated {when}")
    if r.get("status"):
        parts.append(f"status {r['status']}")
    conclusion = r.get("conclusion")
    if isinstance(conclusion, str) and conclusion.strip():
        parts.append(f"conclusion: {conclusion.strip()}")
    return _join(parts)


def _patient(r: dict[str, Any]) -> str | None:
    parts = [f"Patient {patient_display_name(r)}"]
    if r.get("gender"):
        parts.append(f"gender {r['gender']}")
    if r.get("birthDate"):
        parts.append(f"born {r['birthDate']}")
    mrn = patient_mrn(r)
    if mrn:
        parts.append(f"MRN {mrn}")
    return _join(parts)


MAPPERS: dict[str, Callable[[dict[str, Any]], str | None]] = {
    "Observation": _observation,
    "Condition": _condition,
    "MedicationRequest": _medication_request,
    "MedicationStatement": _medication_statement,
    "AllergyIntolerance": _allergy,
    "Immunization": _immunization,
    "Encounter": _encounter,
    "Procedure": _procedure,
    "DiagnosticReport": _diagnostic_report,
    "Patient": _patient,
}


def resource_fact(resource: dict[str, Any]) -> str | None:
    """One fact sentence for a typed resource, or None when the model must read it."""
    if not isinstance(resource, dict):
        return None
    mapper = MAPPERS.get(str(resource.get("resourceType") or ""))
    if mapper is None:
        return None
    try:
        return mapper(resource) or None
    except (AttributeError, TypeError, ValueError, IndexError, KeyError):
        return None  # malformed resource: fall back to the model rather than crash


# --- Structured values for code-side computation (hybrid H1) -----------------
# The fact sentence is what the model reads and the verifier checks; these typed
# values are what code computes ages, series and counts from. They are taken
# from the same resource fields as the sentence, so a derived number always
# matches the cited fact text.

_DATE_FIELDS: dict[str, tuple[str, ...]] = {
    "Condition": ("onsetDateTime", "recordedDate"),
    "MedicationRequest": ("authoredOn",),
    "MedicationStatement": ("effectiveDateTime",),
    "AllergyIntolerance": ("recordedDate",),
    "Immunization": ("occurrenceDateTime",),
    "Procedure": ("performedDateTime",),
}


def _first_code(concept: Any) -> tuple[str, str]:
    """(system label, code) of the first coding with a code."""
    label = _code_label(concept)
    if not label:
        return "", ""
    system, _, code = label.partition(" ")
    return system, code


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _resource_date(r: dict[str, Any], resource_type: str) -> str:
    if resource_type in ("Observation", "DiagnosticReport"):
        return _effective_date(r)
    if resource_type == "Encounter":
        period = r.get("period") if isinstance(r.get("period"), dict) else {}
        return _date(period.get("start"))
    for key in _DATE_FIELDS.get(resource_type, ()):
        if _date(r.get(key)):
            return _date(r.get(key))
    for key in ("performedPeriod", "effectivePeriod"):
        if isinstance(r.get(key), dict) and _date(r[key].get("start")):
            return _date(r[key].get("start"))
    return ""


def _resource_name(r: dict[str, Any], resource_type: str) -> str:
    """What the record is about (test, condition, drug), for binding claims to it."""
    if resource_type in ("MedicationRequest", "MedicationStatement"):
        ref = r.get("medicationReference")
        return _concept_text(r.get("medicationCodeableConcept")) or (
            str(ref.get("display") or "") if isinstance(ref, dict) else "")
    if resource_type == "Encounter":
        return " ".join(filter(None, (_concept_text(t) for t in r.get("type") or [])))
    return _concept_text(r.get("vaccineCode" if resource_type == "Immunization" else "code"))


def resource_data(resource: dict[str, Any]) -> dict[str, Any]:
    """Typed values of a mapped resource: date, and for quantities code/value/unit."""
    if not isinstance(resource, dict):
        return {}
    resource_type = str(resource.get("resourceType") or "")
    data: dict[str, Any] = {}
    if resource_type == "Patient":
        birth = _date(resource.get("birthDate"))
        if birth:
            data["birth_date"] = birth
        return data
    when = _resource_date(resource, resource_type)
    if when:
        data["date"] = when
    name = _resource_name(resource, resource_type)
    if name:
        data["name"] = name
    if resource_type == "Observation":
        quantity = resource.get("valueQuantity")
        value = _number(quantity.get("value")) if isinstance(quantity, dict) else None
        system, code = _first_code(resource.get("code"))
        if value is not None and code:
            data.update(
                code=code,
                system=system,
                display=_concept_text(resource.get("code")) or code,
                value=value,
                unit=str(quantity.get("unit") or quantity.get("code") or ""),
            )
    return data
