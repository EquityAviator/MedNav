"""Deterministic question router (roadmap P0, L3 + R1).

Most clinician questions name one thing: a lab, a list of conditions, the
medications, allergies, visits. For those the retrieval plan is known in code,
including the LOINC filter for named labs, so the planner model call (5-25 s at
~30 tok/s) is skipped.

The router is deliberately conservative: it only answers when it recognises the
question, and it abstains (returns None) for anything open-ended (summaries,
comparisons, "which resources", unknown terms). The LLM planner handles those.
"""

from __future__ import annotations

import re
from typing import Any

from app.agent.state import PlanItem

# Open-ended or meta questions: always leave these to the model planner.
_ABSTAIN_RE = re.compile(
    r"\b(?:summar\w*|overview|everything|history|compare|comparison|versus|vs\.?|"
    r"which\s+(?:fhir\s+)?(?:resources|sources|record\s+types)|backend|why)\b",
    re.IGNORECASE,
)

# Named labs and vitals -> LOINC codes (comma = FHIR OR search). Order matters:
# specific terms come before generic ones ("hemoglobin a1c" before "hemoglobin").
_LABS: list[tuple[str, str, str]] = [
    (r"hb\s?a1c|a1c|glycated\s+h[ae]moglobin|glycosylated\s+h[ae]moglobin|h[ae]moglobin\s+a1c", "4548-4,17856-6,4549-2", "HbA1c"),
    (r"ldl", "18262-6,13457-7,2089-1", "LDL cholesterol"),
    (r"hdl", "2085-9", "HDL cholesterol"),
    (r"triglycerides?", "2571-8", "triglycerides"),
    (r"(?:total\s+)?cholesterol", "2093-3", "total cholesterol"),
    (r"glucose|blood\s+sugar", "2345-7,2339-0", "glucose"),
    (r"e?gfr|glomerular\s+filtration", "33914-3,62238-1,48642-3,48643-1", "eGFR"),
    (r"creatinine", "2160-0,38483-4", "creatinine"),
    (r"sodium", "2951-2", "sodium"),
    (r"potassium", "2823-3", "potassium"),
    (r"h[ae]moglobin|\bhgb\b", "718-7", "hemoglobin"),
    (r"blood\s+pressure|\bbp\b|systolic|diastolic", "85354-9,8480-6,8462-4", "blood pressure"),
    (r"heart\s+rate|pulse", "8867-4", "heart rate"),
    (r"body\s+weight|\bweight\b", "29463-7", "body weight"),
    (r"body\s+height|\bheight\b", "8302-2", "body height"),
    (r"\bbmi\b|body\s+mass", "39156-5", "BMI"),
    (r"temperature", "8310-5", "body temperature"),
    (r"spo2|oxygen\s+saturation|o2\s+sat", "2708-6,59408-5", "oxygen saturation"),
    (r"respiratory\s+rate", "9279-1", "respiratory rate"),
]
_LAB_RES = [(re.compile(rf"\b(?:{pattern})", re.IGNORECASE), codes, label) for pattern, codes, label in _LABS]

_TYPES: list[tuple[str, str]] = [
    ("Condition", r"conditions?|diagnos\w*|problems?|diseases?|comorbid\w*"),
    ("MedicationRequest", (
        r"medications?|meds|drugs?|prescri\w*|metformin|insulin|lisinopril|"
        r"atorvastatin|simvastatin|amlodipine|aspirin|losartan|levothyroxine|"
        r"metoprolol|omeprazole|albuterol|warfarin|apixaban|gabapentin"
    )),
    ("AllergyIntolerance", r"allerg\w*|intoleran\w*"),
    ("Immunization", r"immuni[sz]\w*|vaccin\w*"),
    ("Encounter", r"encounters?|visits?|admission\w*|admitted|appointments?"),
    ("Procedure", r"procedures?|surger\w*|surgical|operations?"),
    ("DiagnosticReport", r"diagnostic\s+reports?|imaging|radiology|x-?rays?|mri|ct\s+scans?"),
    ("Patient", r"who\s+is|how\s+old|\bage\b|date\s+of\s+birth|born|gender|\bsex\b|demographic\w*|mrn"),
]
_TYPE_RES = [(rtype, re.compile(rf"\b(?:{pattern})", re.IGNORECASE)) for rtype, pattern in _TYPES]

_GENERIC_OBS_RE = re.compile(r"\b(?:labs?|laborator\w*|observations?|results?|vitals?|vital\s+signs?)\b", re.IGNORECASE)
_EXPLICIT_CODE_RE = re.compile(r"\b(?:coded|code|loinc)\s+(\d{1,7}-\d)\b", re.IGNORECASE)


def route_question(question: str, manifest: dict[str, Any] | None) -> list[PlanItem] | None:
    """Return a retrieval plan for a recognised question, or None to use the planner."""
    text = (question or "").strip()
    if not text or _ABSTAIN_RE.search(text):
        return None

    plan: list[PlanItem] = []
    seen: set[tuple[str, str | None]] = set()

    def add(resource_type: str, code: str | None, why: str) -> None:
        key = (resource_type, code)
        if key not in seen:
            seen.add(key)
            plan.append({"resource_type": resource_type, "filter_code": code, "rationale": f"router: {why}"})

    explicit = _EXPLICIT_CODE_RE.search(text)
    if explicit:
        add("Observation", explicit.group(1), f"explicit code {explicit.group(1)}")
    else:
        for pattern, codes, label in _LAB_RES:
            if pattern.search(text):
                add("Observation", codes, label)
                break  # one named lab per question; several -> leave it to the planner below

    for resource_type, pattern in _TYPE_RES:
        if pattern.search(text):
            add(resource_type, None, resource_type)

    if not plan and _GENERIC_OBS_RE.search(text):
        add("Observation", None, "laboratory or vital results")

    # Two named labs, or a named lab plus generic words, is fine; but a question
    # that mixes many unrelated types is open-ended: let the planner decide.
    if not plan or len(plan) > 3:
        return None
    return plan
