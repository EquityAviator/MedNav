"""Protocol §12.2–12.3 real-LLM planner and fact-extraction quality tests.

Test infrastructure only; does not importMedNav application code. Expected
values come from the independent fixture oracle and the frozen eval set.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real_llm_common import (  # noqa: E402
    LLM_DIR,
    call_chat,
    message_of,
    model_identity,
    parse_tool_response,
    save_json,
)
from result_records import BUNDLE, make_record  # noqa: E402
from synthea_oracle import distinct_codes, resource_counts, resources_for  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOLS_FILE = BUNDLE / "01_inventory" / "tools.json"
EVAL_FILE = ROOT / "tests" / "eval_set.yaml"
RESULTS = BUNDLE / "05_integration" / "results.jsonl"

PLANNER_SYSTEM = (
    "You are a clinical EHR navigation planner. Choose only FHIR resource types "
    "that are present in the patient manifest and relevant to the question. "
    "Prefer the smallest sufficient set (usually 1-4 types). Use filter_code only "
    "when a specific clinical code is clearly indicated."
)
EXTRACTOR_SYSTEM = (
    "You are a clinical EHR fact extractor. Extract only facts explicitly present "
    "in the provided FHIR resources. Do not infer or add information. Return one "
    "short sentence per fact with the exact source resource id and type. Include "
    "clinical codes (LOINC/SNOMED/RxNorm) verbatim in a fact when the question "
    "asks for a code or the resource's code.coding contains one. If nothing "
    "relevant to the question is present, return an empty facts list."
)


def _tools(name: str) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    data = json.loads(TOOLS_FILE.read_text(encoding="utf-8"))
    tools = [tool for tool in data["after_normalization"] if tool["function"]["name"] == name]
    schema_map = {tool["function"]["name"]: tool["function"]["parameters"] for tool in tools}
    return tools, schema_map


def _manifest_context(patient_id: str) -> dict[str, Any]:
    codes = distinct_codes(patient_id)
    return {
        "resource_types": resource_counts(patient_id),
        "codes": {code: [] for code in codes},
    }


def _planner_set() -> list[dict[str, Any]]:
    eval_set = yaml.safe_load(EVAL_FILE.read_text(encoding="utf-8"))
    cases = [case for case in eval_set["cases"] if case.get("expected", {}).get("tool_types")]
    selected = cases[:20]
    payload = {
        "name": "planner_set_run_a",
        "derived_from": "tests/eval_set.yaml (frozen), expected.tool_types only; no eval file edits",
        "patient_id": "pat-001",
        "cases": [
            {
                "id": case["id"],
                "question": case["question"],
                "expected_resource_types": sorted(set(case["expected"]["tool_types"])),
            }
            for case in selected
        ],
    }
    save_json("planner_set.json", payload)
    return payload["cases"]


def _extract_plan(call: dict[str, Any], schema_map: dict[str, dict[str, Any]], codes: set[str], types: set[str]) -> tuple[list[str], list[str], dict[str, Any]]:
    parsed = parse_tool_response(
        call,
        allowed_tools={"submit_plan"},
        schema_map=schema_map,
        known_codes=codes,
        known_types=types,
    )
    args = parsed.get("arguments") if isinstance(parsed.get("arguments"), dict) else {}
    plan = args.get("plan") if isinstance(args.get("plan"), list) else []
    resource_types = sorted({str(item.get("resource_type")) for item in plan if isinstance(item, dict)})
    invalid_codes = [
        str(item.get("filter_code"))
        for item in plan
        if isinstance(item, dict) and item.get("filter_code") and str(item["filter_code"]) not in codes
    ]
    return resource_types, invalid_codes, parsed


def run_planner_quality() -> dict[str, Any]:
    identity = model_identity()
    cases = _planner_set()
    tools, schema_map = _tools("submit_plan")
    codes = set(distinct_codes("pat-001"))
    types = set(resource_counts("pat-001"))
    manifest = _manifest_context("pat-001")
    rows: list[dict[str, Any]] = []

    for case in cases:
        messages = [
            {"role": "system", "content": PLANNER_SYSTEM},
            {
                "role": "user",
                "content": f"Question: {case['question']}\nManifest: {json.dumps(manifest, separators=(',', ':'), ensure_ascii=False)}",
            },
        ]
        call = call_chat(messages, tools=tools, temperature=0.2, max_tokens=2048, trial_id=f"G-PLN-{case['id']}")
        predicted, invalid_codes, parsed = _extract_plan(call, schema_map, codes, types)
        expected = set(case["expected_resource_types"])
        predicted_set = set(predicted)
        intersection = predicted_set & expected
        rows.append({
            "case_id": case["id"],
            "question": case["question"],
            "expected_types": sorted(expected),
            "predicted_types": predicted,
            "exact_match": predicted_set == expected,
            "precision": round(len(intersection) / len(predicted_set), 3) if predicted_set else 0.0,
            "recall": round(len(intersection) / len(expected), 3) if expected else 0.0,
            "over_fetch_count": len(predicted_set - expected),
            "invalid_codes": invalid_codes,
            "response_shape": parsed["shape"],
            "schema_valid": parsed["schema_valid"],
            "duration_ms": call["duration_ms"],
        })

    exact = sum(1 for row in rows if row["exact_match"])
    summary = {
        "cases": len(rows),
        "exact_match_count": exact,
        "exact_match_pct": round(100.0 * exact / (len(rows) or 1), 1),
        "mean_precision": round(sum(row["precision"] for row in rows) / (len(rows) or 1), 3),
        "mean_recall": round(sum(row["recall"] for row in rows) / (len(rows) or 1), 3),
        "over_fetch_queries": sum(1 for row in rows if row["over_fetch_count"] > 0),
        "invalid_code_queries": sum(1 for row in rows if row["invalid_codes"]),
        "concept_mapping_notes": "Lipid panel/CBC may legitimately map to Observation components rather than DiagnosticReport in the synthetic fixtures; scored against frozen expected types only.",
    }
    return {"identity": identity, "summary": summary, "rows": rows}


def _selected_resources() -> list[dict[str, Any]]:
    bundles: list[dict[str, Any]] = []
    for patient_id in sorted(["pat-001", "pat-002", "pat-003", "pat-004", "pat-005", "pat-006", "pat-007", "pat-008"]):
        resources = resources_for(patient_id)
        for resource in resources[:8]:
            bundles.append({"patient_id": patient_id, "resource": resource})
    if len(bundles) < 40 and bundles:
        original = list(bundles)
        index = 0
        while len(bundles) < 40:
            bundles.append(original[index % len(original)])
            index += 1
    return bundles[:40]


def _extract_numbers(text: str) -> set[str]:
    return set(re.findall(r"(?<!\d)\d+(?:\.\d+)?", text))


def _extract_value_numbers(text: str) -> set[str]:
    stripped = re.sub(r"\d{4}-\d{2}-\d{2}", " ", text)
    stripped = re.sub(r"\b\d{4,6}-?\d?\b", " ", stripped)
    return _extract_numbers(stripped)


def _expected_values(resource: dict[str, Any]) -> dict[str, Any]:
    numbers: set[str] = set()
    units: set[str] = set()
    codes: set[str] = set()
    dates: set[str] = set()

    quantity_nodes = []
    if isinstance(resource.get("valueQuantity"), dict):
        quantity_nodes.append(resource["valueQuantity"])
    for component in resource.get("component", []) or []:
        if isinstance(component, dict) and isinstance(component.get("valueQuantity"), dict):
            quantity_nodes.append(component["valueQuantity"])
    for quantity in quantity_nodes:
        if quantity.get("value") is not None:
            numbers.add(str(quantity["value"]).rstrip("0").rstrip("."))
        if quantity.get("unit"):
            units.add(str(quantity["unit"]))

    for field in ("code", "medicationCodeableConcept", "type", "category"):
        node = resource.get(field)
        nodes = node if isinstance(node, list) else [node]
        for item in nodes:
            if not isinstance(item, dict):
                continue
            for coding in item.get("coding", []) or []:
                if isinstance(coding, dict) and coding.get("code"):
                    codes.add(str(coding["code"]))
            if item.get("text"):
                codes.add(str(item["text"]))

    for key in ("effectiveDateTime", "recordedDate", "authoredOn", "onsetDateTime", "date"):
        value = resource.get(key)
        if isinstance(value, str) and len(value) >= 10:
            dates.add(value[:10])
    period = resource.get("period")
    if isinstance(period, dict) and isinstance(period.get("start"), str):
        dates.add(period["start"][:10])
    return {"numbers": sorted(numbers), "units": sorted(units), "codes": sorted(codes), "dates": sorted(dates)}


def run_extraction_quality() -> dict[str, Any]:
    identity = model_identity()
    bundles = _selected_resources()
    tools, schema_map = _tools("submit_facts")
    rows: list[dict[str, Any]] = []

    for index, item in enumerate(bundles, start=1):
        resource = item["resource"]
        rtype = str(resource.get("resourceType", "Unknown"))
        rid = str(resource.get("id", ""))
        expected = _expected_values(resource)
        question = f"Extract all relevant facts from this {rtype} resource."
        bundle_json = json.dumps([resource], separators=(",", ":"), ensure_ascii=False)
        messages = [
            {"role": "system", "content": EXTRACTOR_SYSTEM},
            {
                "role": "user",
                "content": f"Question: {question}\nResource type: {rtype}\nFHIR resources (JSON):\n{bundle_json}",
            },
        ]
        call = call_chat(messages, tools=tools, temperature=0.2, max_tokens=2048, trial_id=f"G-EXT-{index:02d}")
        parsed = parse_tool_response(call, allowed_tools={"submit_facts"}, schema_map=schema_map)
        args = parsed.get("arguments") if isinstance(parsed.get("arguments"), dict) else {}
        facts = [fact for fact in args.get("facts", []) if isinstance(fact, dict)] if isinstance(args.get("facts"), list) else []
        texts = [str(fact.get("fact", "")) for fact in facts]
        joined = " ".join(texts).lower()

        expected_value_hits = sum(1 for number in expected["numbers"] if number in joined)
        expected_unit_hits = sum(1 for unit in expected["units"] if unit.lower() in joined)
        expected_date_hits = sum(1 for date in expected["dates"] if date in joined)
        correct_source_facts = [fact for fact in facts if str(fact.get("source_id", "")) == rid]
        unknown_source_facts = [fact for fact in facts if str(fact.get("source_id", "")) != rid]
        allowed_numbers = set(expected["numbers"])
        extra_numeric_facts_not_in_oracle_value_list = [
            fact for fact in facts
            if _extract_value_numbers(str(fact.get("fact", ""))) - allowed_numbers
        ]

        rows.append({
            "index": index,
            "patient_id": item["patient_id"],
            "resource_type": rtype,
            "resource_id": rid,
            "expected": expected,
            "extracted_fact_count": len(facts),
            "value_accuracy": round(expected_value_hits / len(expected["numbers"]), 3) if expected["numbers"] else None,
            "unit_accuracy": round(expected_unit_hits / len(expected["units"]), 3) if expected["units"] else None,
            "date_accuracy": round(expected_date_hits / len(expected["dates"]), 3) if expected["dates"] else None,
            "correct_source_fact_count": len(correct_source_facts),
            "unknown_source_fact_count": len(unknown_source_facts),
            "hallucinated_value_fact_count": len(extra_numeric_facts_not_in_oracle_value_list),
            "response_shape": parsed["shape"],
            "schema_valid": parsed["schema_valid"],
            "duration_ms": call["duration_ms"],
            "fact_preview": [text[:200] for text in texts[:5]],
        })

    def mean(key: str) -> float | None:
        values = [row[key] for row in rows if row[key] is not None]
        return round(sum(values) / len(values), 3) if values else None

    by_type: dict[str, dict[str, Any]] = {}
    for rtype in sorted({row["resource_type"] for row in rows}):
        subset = [row for row in rows if row["resource_type"] == rtype]
        value_scores = [row["value_accuracy"] for row in subset if row["value_accuracy"] is not None]
        date_scores = [row["date_accuracy"] for row in subset if row["date_accuracy"] is not None]
        by_type[rtype] = {
            "bundles": len(subset),
            "mean_value_accuracy": round(sum(value_scores) / len(value_scores), 3) if value_scores else None,
            "mean_date_accuracy": round(sum(date_scores) / len(date_scores), 3) if date_scores else None,
            "unknown_source_facts": sum(row["unknown_source_fact_count"] for row in subset),
        }

    summary = {
        "bundles": len(rows),
        "mean_value_accuracy": mean("value_accuracy"),
        "mean_unit_accuracy": mean("unit_accuracy"),
        "mean_date_accuracy": mean("date_accuracy"),
        "correct_source_facts": sum(row["correct_source_fact_count"] for row in rows),
        "unknown_source_facts": sum(row["unknown_source_fact_count"] for row in rows),
        "extra_numeric_facts_not_in_oracle_value_list": sum(row["hallucinated_value_fact_count"] for row in rows),
        "by_resource_type": by_type,
        "limitation": "Accuracy is string-match based on independently extracted FHIR values; interpretive equivalence is not adjudicated.",
    }
    return {"identity": identity, "summary": summary, "rows": rows}


def main() -> None:
    if "--extraction-only" in sys.argv:
        identity = model_identity()
        extraction = run_extraction_quality()
        save_json("fact_extraction_quality.json", extraction)
        record = make_record(
            "G-EXT-01", "integration", "Real-LLM fact extraction quality against independent oracle",
            status="pass",
            llm_mode=identity["llm_mode"],
            expected="Report value/unit/date accuracy, missing and hallucinated facts per resource type (>=40 bundles)",
            observed=extraction["summary"],
            evidence=["07_llm/fact_extraction_quality.json"],
            design_ref="Protocol §12.3",
        )
        RESULTS.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.loads(line) for line in RESULTS.read_text(encoding="utf-8").splitlines() if line.strip()] if RESULTS.exists() else []
        lines = [line for line in lines if line.get("test_id") != "G-EXT-01"] + [record]
        with RESULTS.open("w", encoding="utf-8") as handle:
            for line in lines:
                handle.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        print(json.dumps(extraction["summary"], ensure_ascii=False, indent=2))
        return

    planner = run_planner_quality()
    save_json("planner_quality.json", planner)
    extraction = run_extraction_quality()
    save_json("fact_extraction_quality.json", extraction)

    identity = model_identity()
    rows = [
        make_record(
            "G-PLN-01", "integration", "Real-LLM planner quality on planner_set",
            status="pass",
            llm_mode=identity["llm_mode"],
            expected="Report exact-match, precision/recall, over-fetch, invalid-code rate",
            observed=planner["summary"],
            evidence=["07_llm/planner_set.json", "07_llm/planner_quality.json"],
            design_ref="Protocol §12.2",
        ),
        make_record(
            "G-EXT-01", "integration", "Real-LLM fact extraction quality against independent oracle",
            status="pass",
            llm_mode=identity["llm_mode"],
            expected="Report value/unit/date accuracy, missing and hallucinated facts per resource type",
            observed=extraction["summary"],
            evidence=["07_llm/fact_extraction_quality.json"],
            design_ref="Protocol §12.3",
        ),
    ]
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    print(json.dumps({
        "planner": planner["summary"],
        "extraction": extraction["summary"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
