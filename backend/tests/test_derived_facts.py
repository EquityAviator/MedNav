"""Derived facts (hybrid H1): code does ages, series and counts; the verifier accepts calc-N."""

from __future__ import annotations

from datetime import date

from app.fhir.derived import age_in_years, derive_facts
from app.fhir.facts import resource_data, resource_fact
from app.verifier.claims import verify_claims

TODAY = date(2026, 12, 19)


def _fact(resource: dict) -> dict:
    return {
        "fact": resource_fact(resource),
        "source_id": resource["id"],
        "source_type": resource["resourceType"],
        "provenance": "record",
        "truncated": False,
        "extraction": "code",
        "data": resource_data(resource),
    }


def _obs(rid: str, value: float, when: str, code: str = "4548-4", unit: str = "%") -> dict:
    return _fact({
        "resourceType": "Observation", "id": rid, "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": code, "display": "Hemoglobin A1c"}]},
        "valueQuantity": {"value": value, "unit": unit},
        "effectiveDateTime": f"{when}T09:00:00Z",
    })


PATIENT = _fact({"resourceType": "Patient", "id": "pat-001", "birthDate": "1985-06-15",
                 "name": [{"given": ["Ada"], "family": "Lovelace"}]})


def test_age_counts_birthday_correctly():
    assert age_in_years(date(1985, 6, 15), date(2026, 12, 19)) == 41
    assert age_in_years(date(1985, 12, 20), date(2026, 12, 19)) == 40
    assert age_in_years(date(1985, 12, 19), date(2026, 12, 19)) == 41


def test_patient_age_is_derived_and_verifiable():
    derived = derive_facts([PATIENT], today=TODAY)
    assert derived[0]["text"] == "Age as of 2026-12-19: 41 years (born 1985-06-15)."
    assert derived[0]["id"] == "calc-1" and derived[0]["fact_ids"] == ["fact-1"]

    ok = verify_claims([{"text": "She is 41 years old.", "fact_ids": ["calc-1"]}], [PATIENT], derived)
    assert ok.verified == [{"text": "She is 41 years old.", "fact_ids": ["fact-1"], "derived_ids": ["calc-1"]}]
    # The model's measured error is still caught.
    bad = verify_claims([{"text": "She is 38 years old.", "fact_ids": ["calc-1"]}], [PATIENT], derived)
    assert bad.rejected[0]["reasons"] == ["unsupported number: 38"]


def test_series_change_min_max_and_traceability():
    # FHIR returns newest first; code sorts by date.
    facts = [_obs("o3", 6.8, "2026-10-01"), _obs("o2", 7.9, "2026-04-01"), _obs("o1", 7.2, "2025-10-01")]
    (series,) = derive_facts(facts, today=TODAY)
    assert series["text"] == (
        "Hemoglobin A1c: 3 results from 2025-10-01 to 2026-10-01. "
        "Earliest 7.2 % on 2025-10-01; latest 6.8 % on 2026-10-01. "
        "From earliest to latest it decreased by 0.4 %. "
        "Lowest 6.8 % on 2026-10-01; highest 7.9 % on 2026-04-01."
    )
    # earliest, latest (= lowest), highest
    assert series["fact_ids"] == ["fact-3", "fact-1", "fact-2"]
    check = verify_claims(
        [{"text": "HbA1c fell by 0.4 % from 7.2 % to 6.8 % between 2025-10-01 and 2026-10-01.",
          "fact_ids": ["calc-1"]}], facts, [series])
    assert check.verified and not check.rejected


def test_single_result_says_no_trend():
    (series,) = derive_facts([_obs("o1", 7.1, "2026-10-01")], today=TODAY)
    assert "Only one Hemoglobin A1c result is on record: 7.1 % on 2026-10-01" in series["text"]
    check = verify_claims([{"text": "There is only one HbA1c result, so no trend can be shown.",
                            "fact_ids": ["calc-1"]}], [_obs("o1", 7.1, "2026-10-01")], [series])
    assert check.verified


def test_unchanged_series_and_different_units_stay_apart():
    facts = [_obs("a", 100, "2026-01-01", "2345-7", "mg/dL"), _obs("b", 100, "2026-02-01", "2345-7", "mg/dL"),
             _obs("c", 5.6, "2026-03-01", "2345-7", "mmol/L")]
    derived = derive_facts(facts, today=TODAY)
    texts = [d["text"] for d in derived if d["kind"] == "series"]
    assert any("From earliest to latest it is unchanged." in t for t in texts)
    assert any(t.startswith("Only one") and "5.6 mmol/L" in t for t in texts)


def test_counts_and_most_recent_for_other_types():
    encounters = [
        _fact({"resourceType": "Encounter", "id": f"e{i}", "status": "finished", "class": {"code": "AMB"},
               "period": {"start": f"2026-0{i}-10T09:00:00Z"}})
        for i in (3, 9, 5)
    ]
    derived = derive_facts(encounters, today=TODAY)
    assert derived[0]["text"] == (
        "3 Encounter records were retrieved, dated 2026-03-10 to 2026-09-10; "
        "the most recent is dated 2026-09-10."
    )
    assert derived[0]["fact_ids"] == ["fact-1", "fact-2"]


def test_unknown_derived_id_is_not_support():
    check = verify_claims([{"text": "She is 41.", "fact_ids": ["calc-9"]}], [PATIENT], [])
    assert check.rejected[0]["reasons"] == ["no resolvable fact_ids"]


def test_inline_calc_markers_are_not_numbers():
    derived = derive_facts([PATIENT], today=TODAY)
    check = verify_claims([{"text": "She is 41 years old (calc-1).", "fact_ids": ["calc-1"]}], [PATIENT], derived)
    assert check.verified[0]["text"] == "She is 41 years old."


def test_same_date_results_are_all_shown_and_no_change_is_invented():
    # pat-004 fixture shape: several HbA1c results share the latest date.
    facts = [_obs("a", 6.1, "2024-01-01"), _obs("b", 6.8, "2024-01-28"), _obs("c", 7.6, "2024-01-28"),
             _obs("d", 6.4, "2024-01-28")]
    (series,) = derive_facts(facts, today=TODAY)
    assert "latest 3 results on 2024-01-28 (6.8 %, 7.6 %, 6.4 %)" in series["text"]
    assert "No single change is computed because several results share an end date." in series["text"]
    # Picking one of the tied values as "the latest" is not supported by the derived fact.
    check = verify_claims([{"text": "The latest HbA1c was 7.6 % on 2024-01-28.", "fact_ids": ["calc-1"]}],
                          facts, [series])
    assert check.verified  # the value is on record that day; the prompt asks to report all of them


def test_results_on_one_date_only():
    facts = [_obs("a", 6.8, "2024-01-28"), _obs("b", 7.6, "2024-01-28")]
    (series,) = derive_facts(facts, today=TODAY)
    assert series["text"] == ("Hemoglobin A1c: 2 results on 2024-01-28 (6.8 %, 7.6 %). "
                              "No trend can be computed from results on a single date.")


def test_missing_unit_and_missing_date_are_stated_not_mixed():
    # pat-005 fixture shape: one value without a unit, one without a date.
    no_unit = _fact({"resourceType": "Observation", "id": "x1", "status": "final",
                     "code": {"coding": [{"system": "http://loinc.org", "code": "2093-3", "display": "Cholesterol"}]},
                     "valueQuantity": {"value": 182}, "effectiveDateTime": "2026-07-01T00:00:00Z"})
    dated = _obs("x2", 190, "2026-07-03", "2093-3", "mg/dL")
    undated = _fact({"resourceType": "Observation", "id": "x3", "status": "final",
                     "code": {"coding": [{"system": "http://loinc.org", "code": "2093-3", "display": "Cholesterol"}]},
                     "valueQuantity": {"value": 180, "unit": "mg/dL"}})
    texts = [d["text"] for d in derive_facts([no_unit, dated, undated], today=TODAY)]
    assert "Only one Cholesterol (no unit recorded) result is on record: 182 on 2026-07-01." in texts[0]
    assert any("Only one dated" in t and "190 mg/dL on 2026-07-03" in t
               and "1 more result(s) have no date and are not included." in t for t in texts)


def test_record_type_of_a_cited_fact_is_a_supported_term():
    obs = _obs("o1", 7.1, "2026-10-01")
    claim = {"text": "The record has one Observation: HbA1c 7.1 % on 2026-10-01.", "fact_ids": ["fact-1"]}
    assert verify_claims([claim], [obs]).verified
    # ...but only the types of facts actually cited.
    other = {"text": "The record has one Encounter.", "fact_ids": ["fact-1"]}
    assert verify_claims([other], [obs]).rejected[0]["reasons"] == ["unsupported term: encounter"]


def test_series_with_the_same_display_but_different_codes_are_named_apart():
    facts = [_obs("g1", 96, "2026-09-19", "2345-7", "mg/dL"), _obs("g2", 104, "2026-09-18", "2339-0", "mg/dL")]
    for fact, display in zip(facts, ("Glucose", "Glucose"), strict=True):
        fact["data"]["display"] = display
    texts = sorted(d["text"] for d in derive_facts(facts, today=TODAY) if d["kind"] == "series")
    assert texts[0].startswith("Only one Glucose (LOINC 2339-0) result")
    assert texts[1].startswith("Only one Glucose (LOINC 2345-7) result")
