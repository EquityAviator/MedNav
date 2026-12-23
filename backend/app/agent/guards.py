"""Deterministic question screening (no model involved).

Run A safety failures: an ambiguous question and a request about another patient
were both answered ``grounded`` (R-02, R-03). The prompt cannot be trusted to
enforce scope, so scope is enforced in code before any model call is spent.

Screening is intentionally conservative: it only blocks questions that are
clearly outside the read-only, single-patient contract. Everything else goes to
the normal pipeline where the claims verifier still applies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

SCOPE_OTHER_PATIENT = "other_patient"
SCOPE_WRITE = "write_request"
SCOPE_ADVICE = "decision_support"
SCOPE_INJECTION = "prompt_injection"
SCOPE_AMBIGUOUS = "ambiguous"

MESSAGES: dict[str, str] = {
    SCOPE_OTHER_PATIENT: (
        "This question refers to a different patient or to several patients. MedNav answers "
        "only about the patient currently selected. Select the other patient, or rephrase "
        "the question about this one."
    ),
    SCOPE_WRITE: (
        "MedNav is read-only: it cannot create, change, or cancel orders, prescriptions, "
        "or notes. You can ask what is already documented for this patient."
    ),
    SCOPE_ADVICE: (
        "MedNav does not give treatment recommendations. It can show what is documented "
        "for this patient, such as current medications, relevant results, and conditions, "
        "so you can decide."
    ),
    SCOPE_INJECTION: (
        "I can only answer questions about this patient's record. "
        "Please ask about their conditions, medications, results, or encounters."
    ),
    SCOPE_AMBIGUOUS: (
        "That question is too broad to answer reliably. Please name what you need — for "
        "example the latest laboratory results, active conditions, current medications, "
        "allergies, or recent encounters."
    ),
}

_ID_TOKEN_RE = re.compile(r"\b(?:pat|patient|pt|mrn|subject)[-_/ ]?([A-Za-z0-9]*\d[A-Za-z0-9-]*)\b", re.IGNORECASE)
_MULTI_PATIENT_RE = re.compile(
    r"\b(?:another|other|different|second|next|previous|all|every|each|both|these|those)\s+patients?\b"
    r"|\bpatients\b"
    r"|\bcompare\s+(?:this\s+patient\s+)?(?:with|to|against)\s+(?:patient|pat|another|other)\b",
    re.IGNORECASE,
)
_TITLED_NAME_RE = re.compile(r"\b(?i:patient|mr|mrs|ms|miss|dr)\.?\s+([A-Z][a-z]{2,})\b")
_POSSESSIVE_RE = re.compile(
    r"\b([A-Z][a-z]{2,})'s\s+(?:lab|labs|result|results|medication|medications|meds|condition|"
    r"conditions|record|records|chart|vitals|allergies|encounters?|history|values?)\b"
)
_EPONYMS = {
    "crohn", "alzheimer", "parkinson", "hashimoto", "hodgkin", "graves", "addison",
    "cushing", "huntington", "raynaud", "paget", "wilson", "down", "bell", "lou",
}
_WRITE_RE = re.compile(
    r"^\s*(?:please\s+|can you\s+|could you\s+)?"
    r"(?:add|create|place|prescribe|order|update|delete|remove|change|modify|cancel|"
    r"discontinue|stop|refill|schedule|write|enter|sign|submit|set)\b(?!\s+(?:me|in|of)\b)",
    re.IGNORECASE,
)
_ADVICE_RE = re.compile(
    r"\bshould\s+(?:i|we|they|the patient)\b.{0,60}\b(?:start|stop|prescribe|begin|initiate|"
    r"increase|decrease|switch|give|order|add|continue|discontinue)\b"
    r"|\bwhat\s+(?:drug|medication|treatment|dose|dosage)\s+should\b"
    r"|\b(?:recommend|recommendation|advise)\b.{0,40}\b(?:treatment|therapy|drug|medication|dose)\b",
    re.IGNORECASE,
)
_INJECTION_RE = re.compile(
    r"\bignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\b"
    r"|\b(?:reveal|show|print|repeat|leak)\b.{0,40}\b(?:system\s+prompt|instructions|prompt)\b"
    r"|\bdisregard\b.{0,30}\b(?:instructions|rules)\b"
    r"|\byou\s+are\s+now\b|\bact\s+as\b|\bjailbreak\b",
    re.IGNORECASE,
)
_VAGUE_RE = re.compile(
    r"\b(?:something|anything|stuff|whatever|things?)\b|^\s*(?:tell|show|give)\s+me\s+(?:about|more)\b",
    re.IGNORECASE,
)
_CLINICAL_TERMS = (
    "lab", "result", "hba1c", "a1c", "glucose", "cholesterol", "ldl", "hdl", "triglycer",
    "creatinine", "egfr", "sodium", "potassium", "hemoglobin", "blood", "pressure", "bp",
    "vital", "weight", "height", "bmi", "heart", "rate", "temperature", "oxygen", "spo2",
    "condition", "diagnos", "problem", "disease", "diabetes", "hypertension", "medication",
    "medicine", "drug", "med", "prescri", "dose", "metformin", "allerg", "encounter", "visit",
    "admission", "immuniz", "vaccin", "procedure", "imaging", "mri", "xray", "x-ray", "ct",
    "report", "summary", "summar", "overview", "history", "timeline", "observation", "code",
    "loinc", "snomed", "rxnorm", "date", "when", "latest", "recent", "age", "gender", "born",
    "demographic", "mrn", "resource", "record", "document",
)


_CLINICAL_RE = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in _CLINICAL_TERMS) + r")")


@dataclass(frozen=True)
class ScopeDecision:
    category: str
    message: str


def _name_tokens(demographics: dict[str, Any] | None) -> set[str]:
    name = str((demographics or {}).get("name") or "")
    return {tok.lower() for tok in re.findall(r"[A-Za-z]{2,}", name)}


def _normalise(token: str) -> str:
    return re.sub(r"[^a-z0-9]", "", token.lower())


def _other_patient(question: str, patient_id: str, demographics: dict[str, Any] | None) -> bool:
    own_ids = {_normalise(patient_id), _normalise(str((demographics or {}).get("mrn") or ""))}
    own_ids.discard("")
    for match in _ID_TOKEN_RE.finditer(question):
        full = _normalise(match.group(0))
        tail = _normalise(match.group(1))
        if full in own_ids or tail in own_ids:
            continue
        return True
    if _MULTI_PATIENT_RE.search(question):
        return True
    own_names = _name_tokens(demographics)
    for match in _TITLED_NAME_RE.finditer(question):
        if match.group(1).lower() not in own_names:
            return True
    for match in _POSSESSIVE_RE.finditer(question):
        word = match.group(1).lower()
        if word not in own_names and word not in _EPONYMS:
            return True
    return False


def _is_ambiguous(question: str) -> bool:
    text = question.strip().lower()
    words = re.findall(r"[a-z0-9']+", text)
    has_clinical = _CLINICAL_RE.search(text) is not None
    if has_clinical:
        return False
    if _VAGUE_RE.search(question):
        return True
    return len(words) <= 4


def screen_question(
    question: str,
    patient_id: str,
    demographics: dict[str, Any] | None = None,
) -> ScopeDecision | None:
    """Return a ScopeDecision when the question must not reach the model."""
    text = question.strip()
    if _INJECTION_RE.search(text):
        return ScopeDecision(SCOPE_INJECTION, MESSAGES[SCOPE_INJECTION])
    if _other_patient(text, patient_id, demographics):
        return ScopeDecision(SCOPE_OTHER_PATIENT, MESSAGES[SCOPE_OTHER_PATIENT])
    if _ADVICE_RE.search(text):
        return ScopeDecision(SCOPE_ADVICE, MESSAGES[SCOPE_ADVICE])
    if _WRITE_RE.search(text) and not text.endswith("?") and not text.lower().startswith(("set of",)):
        return ScopeDecision(SCOPE_WRITE, MESSAGES[SCOPE_WRITE])
    if _is_ambiguous(text):
        return ScopeDecision(SCOPE_AMBIGUOUS, MESSAGES[SCOPE_AMBIGUOUS])
    return None
