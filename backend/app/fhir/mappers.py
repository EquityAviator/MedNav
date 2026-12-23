"""Helpers for turning raw FHIR Patient resources into UI-friendly summaries."""

from __future__ import annotations

from datetime import date
from typing import Any


def patient_display_name(patient: dict[str, Any]) -> str:
    """Return a human-readable name from a FHIR Patient resource."""
    names = patient.get("name")
    if isinstance(names, list):
        for name in names:
            if not isinstance(name, dict):
                continue
            text = name.get("text")
            if isinstance(text, str) and text.strip():
                return text.strip()
            parts: list[str] = []
            given = name.get("given")
            if isinstance(given, list):
                parts.extend(str(g) for g in given if isinstance(g, str) and g.strip())
            family = name.get("family")
            if isinstance(family, str) and family.strip():
                parts.append(family.strip())
            if parts:
                return " ".join(parts)
    return "Unknown Patient"


def patient_mrn(patient: dict[str, Any]) -> str | None:
    """Return the medical record number when present, else the first identifier."""
    identifiers = patient.get("identifier")
    if not isinstance(identifiers, list):
        return None
    first_value: str | None = None
    for identifier in identifiers:
        if not isinstance(identifier, dict):
            continue
        value = identifier.get("value")
        if not isinstance(value, str) or not value.strip():
            continue
        if first_value is None:
            first_value = value
        type_info = identifier.get("type")
        codings = type_info.get("coding") if isinstance(type_info, dict) else None
        if isinstance(codings, list):
            for coding in codings:
                if isinstance(coding, dict) and str(coding.get("code", "")).upper() == "MR":
                    return value
    return first_value


def patient_age(birth_date: str | None, on_date: date | None = None) -> int | None:
    """Compute age in whole years from a FHIR date string (YYYY, YYYY-MM, YYYY-MM-DD)."""
    if not isinstance(birth_date, str) or not birth_date.strip():
        return None
    today = on_date or date.today()
    parts = birth_date.strip().split("-")
    try:
        year = int(parts[0])
    except (ValueError, IndexError):
        return None
    if year < 1850 or year > today.year:
        return None
    month = 1
    day = 1
    if len(parts) >= 2:
        try:
            month = int(parts[1])
        except ValueError:
            month = 1
    if len(parts) >= 3:
        try:
            day = int(parts[2][:2])
        except ValueError:
            day = 1
    age = today.year - year
    if (today.month, today.day) < (month, day):
        age -= 1
    return max(age, 0)


def summarize_patient(patient: dict[str, Any]) -> dict[str, Any]:
    """Compact patient summary for patient lists and the context panel."""
    birth_date = patient.get("birthDate") if isinstance(patient.get("birthDate"), str) else None
    return {
        "id": patient.get("id"),
        "mrn": patient_mrn(patient),
        "name": patient_display_name(patient),
        "gender": patient.get("gender"),
        "birth_date": birth_date,
        "age": patient_age(birth_date),
    }
