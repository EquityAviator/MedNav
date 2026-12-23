"""Deterministic question router (roadmap L3/R1)."""

from __future__ import annotations

import pytest

from app.agent.router import route_question


def _plan(q):
    plan = route_question(q, {})
    return None if plan is None else [(p["resource_type"], p["filter_code"]) for p in plan]


@pytest.mark.parametrize("question,expected", [
    ("What was the most recent HbA1c result and its date?", [("Observation", "4548-4,17856-6,4549-2")]),
    ("What were the patient's LDL cholesterol results?", [("Observation", "18262-6,13457-7,2089-1")]),
    ("Retrieve the HbA1c observations coded 4548-4.", [("Observation", "4548-4")]),
    ("What active conditions are listed for this patient?", [("Condition", None)]),
    ("What is the current metformin order?", [("MedicationRequest", None)]),
    ("Who is this patient and how old are they?", [("Patient", None)]),
    ("List the patient's recent encounters.", [("Encounter", None)]),
    ("What allergy entries are recorded for this patient?", [("AllergyIntolerance", None)]),
    ("List all observation results available for this patient.", [("Observation", None)]),
    ("Latest blood pressure?", [("Observation", "85354-9,8480-6,8462-4")]),
    ("Any conditions and medications?", [("Condition", None), ("MedicationRequest", None)]),
])
def test_routes_recognised_questions(question, expected):
    assert _plan(question) == expected


@pytest.mark.parametrize("question", [
    "Summarize the patient's conditions and medications.",
    "Which FHIR resources were used to answer questions about this patient?",
    "Which sources support the HbA1c answer?",
    "What backend served the latest answer?",
    "Compare this patient's HbA1c with last year.",
    "Find any documented stroke event.",
    "",
])
def test_abstains_on_open_or_unknown_questions(question):
    assert _plan(question) is None


def test_hemoglobin_a1c_is_not_plain_hemoglobin():
    assert _plan("Show the hemoglobin A1c")[0][1].startswith("4548-4")
    assert _plan("Show the hemoglobin")[0][1] == "718-7"
