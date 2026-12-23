"""Independent oracle for MedNav expected values.

Reads synthetic fixture JSON directly. It deliberately does not import any
MedNav application module and does not call the application's FHIR tools.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIRS = [
    ROOT / "tests" / "fixtures" / "synthea",
    ROOT / "scripts" / "sample_data",
]


def _timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def fixture_paths() -> list[Path]:
    paths: list[Path] = []
    for folder in FIXTURE_DIRS:
        if not folder.exists():
            continue
        paths.extend(sorted(folder.glob("*.json")))
    return paths


def load_resources() -> dict[str, list[dict[str, Any]]]:
    """Return patient_id -> list of raw FHIR resources, from fixtures only."""
    by_patient: dict[str, list[dict[str, Any]]] = {}
    for path in fixture_paths():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, list):
            resources = [r for r in payload if isinstance(r, dict)]
        elif isinstance(payload, dict) and payload.get("resourceType") == "Bundle":
            resources = [
                entry["resource"]
                for entry in payload.get("entry", [])
                if isinstance(entry, dict) and isinstance(entry.get("resource"), dict)
            ]
        elif isinstance(payload, dict) and "resourceType" in payload:
            resources = [payload]
        else:
            continue
        patient_ids = [
            str(r["id"])
            for r in resources
            if r.get("resourceType") == "Patient" and r.get("id")
        ]
        patient_id = patient_ids[0] if patient_ids else path.stem
        bucket = by_patient.setdefault(patient_id, [])
        seen_keys = {(str(r.get("resourceType")), str(r.get("id"))) for r in bucket}
        for resource in resources:
            key = (str(resource.get("resourceType")), str(resource.get("id")))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            bucket.append(resource)
    return by_patient


def resources_for(patient_id: str) -> list[dict[str, Any]]:
    return load_resources().get(patient_id, [])


def resource_counts(patient_id: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for resource in resources_for(patient_id):
        rtype = str(resource.get("resourceType", "Unknown"))
        counts[rtype] = counts.get(rtype, 0) + 1
    return dict(sorted(counts.items()))


def codings(resource: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for field in ("code", "medicationCodeableConcept", "type", "category"):
        node = resource.get(field)
        nodes = node if isinstance(node, list) else [node]
        for item in nodes:
            if not isinstance(item, dict):
                continue
            for coding in item.get("coding", []) or []:
                if isinstance(coding, dict) and coding.get("code"):
                    out.append({
                        "code": str(coding["code"]),
                        "system": str(coding.get("system", "")),
                        "display": str(coding.get("display", "")),
                    })
    return out


def distinct_codes(patient_id: str) -> list[str]:
    codes: set[str] = set()
    for resource in resources_for(patient_id):
        for coding in codings(resource):
            codes.add(coding["code"])
    return sorted(codes)


def _resource_time(resource: dict[str, Any]) -> datetime | None:
    for key in ("effectiveDateTime", "effectivePeriod", "issued", "recordedDate", "authoredOn", "onsetDateTime"):
        value = resource.get(key)
        if isinstance(value, dict):
            value = value.get("start")
        parsed = _timestamp(value if isinstance(value, str) else None)
        if parsed:
            return parsed
    period = resource.get("period")
    if isinstance(period, dict):
        return _timestamp(period.get("start") if isinstance(period.get("start"), str) else None)
    return None


def observations(patient_id: str, *, code: str | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for resource in resources_for(patient_id):
        if resource.get("resourceType") != "Observation":
            continue
        codes = {item["code"] for item in codings(resource)}
        if code and code not in codes:
            continue
        values: list[dict[str, Any]] = []
        quantity = resource.get("valueQuantity")
        if isinstance(quantity, dict):
            values.append({
                "value": quantity.get("value"),
                "unit": quantity.get("unit"),
                "system": quantity.get("system"),
                "code": quantity.get("code"),
            })
        for component in resource.get("component", []) or []:
            if not isinstance(component, dict):
                continue
            cq = component.get("valueQuantity")
            if isinstance(cq, dict):
                values.append({
                    "value": cq.get("value"),
                    "unit": cq.get("unit"),
                    "component_codes": [c["code"] for c in codings(component)],
                })
        out.append({
            "id": resource.get("id"),
            "status": resource.get("status"),
            "codes": sorted(codes),
            "display": _display(resource),
            "time": _resource_time(resource).isoformat() if _resource_time(resource) else None,
            "values": values,
            "data_absent_reason": bool(resource.get("dataAbsentReason")),
            "has_long_text": "text" in resource,
            "note": resource.get("note"),
        })
    return out


def _display(resource: dict[str, Any]) -> str:
    for field in ("code", "medicationCodeableConcept", "type"):
        node = resource.get(field)
        nodes = node if isinstance(node, list) else [node]
        for item in nodes:
            if isinstance(item, dict) and item.get("text"):
                return str(item["text"])
            if isinstance(item, dict):
                for coding in item.get("coding", []) or []:
                    if isinstance(coding, dict) and coding.get("display"):
                        return str(coding["display"])
    return ""


def latest_observations(patient_id: str, *, code: str | None = None, limit: int | None = None) -> list[dict[str, Any]]:
    items = observations(patient_id, code=code)
    items.sort(key=lambda item: (_resource_time({"effectiveDateTime": item["time"]}) or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
    return items[:limit] if limit else items


def conditions(patient_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for resource in resources_for(patient_id):
        if resource.get("resourceType") != "Condition":
            continue
        out.append({
            "id": resource.get("id"),
            "display": _display(resource),
            "codes": sorted({c["code"] for c in codings(resource)}),
            "clinical_status": _nested_text(resource.get("clinicalStatus")),
            "onset": _resource_time(resource).isoformat() if _resource_time(resource) else None,
            "recorded_date": resource.get("recordedDate"),
        })
    return out


def _nested_text(node: Any) -> str:
    if isinstance(node, dict):
        if node.get("text"):
            return str(node["text"])
        codings = node.get("coding") or []
        if codings and isinstance(codings[0], dict):
            return str(codings[0].get("code", ""))
        return ""
    return str(node or "")


def medications(patient_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for resource in resources_for(patient_id):
        if resource.get("resourceType") != "MedicationRequest":
            continue
        out.append({
            "id": resource.get("id"),
            "display": _display(resource),
            "codes": sorted({c["code"] for c in codings(resource)}),
            "status": resource.get("status"),
            "intent": resource.get("intent"),
            "authored_on": resource.get("authoredOn"),
        })
    return out


def allergies(patient_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for resource in resources_for(patient_id):
        if resource.get("resourceType") != "AllergyIntolerance":
            continue
        reactions: list[str] = []
        for reaction in resource.get("reaction", []) or []:
            if isinstance(reaction, dict):
                reactions.append(_display(reaction) or str(reaction.get("manifestationText", "")))
        out.append({
            "id": resource.get("id"),
            "display": _display(resource),
            "codes": sorted({c["code"] for c in codings(resource)}),
            "clinical_status": _nested_text(resource.get("clinicalStatus")),
            "reactions": [r for r in reactions if r],
        })
    return out


def encounters(patient_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for resource in resources_for(patient_id):
        if resource.get("resourceType") != "Encounter":
            continue
        out.append({
            "id": resource.get("id"),
            "display": _display(resource),
            "codes": sorted({c["code"] for c in codings(resource)}),
            "status": resource.get("status"),
            "start": _resource_time(resource).isoformat() if _resource_time(resource) else None,
            "end": resource.get("period", {}).get("end") if isinstance(resource.get("period"), dict) else None,
        })
    return out


def patient_demographics(patient_id: str) -> dict[str, Any]:
    for resource in resources_for(patient_id):
        if resource.get("resourceType") == "Patient":
            names = resource.get("name", []) or []
            name = {}
            if names and isinstance(names[0], dict):
                name = names[0]
            return {
                "id": resource.get("id"),
                "name": " ".join([str(name.get("given", [""])[0] or ""), str(name.get("family", ""))]).strip(),
                "gender": resource.get("gender"),
                "birth_date": resource.get("birthDate"),
                "deceased": resource.get("deceasedDateTime") or resource.get("deceasedBoolean"),
                "mrn": next(
                    (str(i.get("value")) for i in resource.get("identifier", []) or [] if isinstance(i, dict) and i.get("value")),
                    "",
                ),
            }
    return {}


def resource_summary(patient_id: str) -> dict[str, Any]:
    return {
        "patient_id": patient_id,
        "demographics": patient_demographics(patient_id),
        "counts": resource_counts(patient_id),
        "distinct_codes": distinct_codes(patient_id),
        "conditions": conditions(patient_id),
        "medications": medications(patient_id),
        "allergies": allergies(patient_id),
        "encounters": encounters(patient_id),
        "latest_observations": latest_observations(patient_id, limit=10),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Independent fixture oracle")
    parser.add_argument("--patient", help="Print summary for one patient")
    parser.add_argument("--patients", action="store_true", help="List known patient ids")
    args = parser.parse_args()
    data = load_resources()
    if args.patients:
        print(json.dumps(sorted(data), ensure_ascii=False, indent=2))
        return
    if args.patient:
        print(json.dumps(resource_summary(args.patient), ensure_ascii=False, indent=2))
        return
    print(json.dumps({pid: resource_counts(pid) for pid in sorted(data)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
