"""Run protocol contract and integration layers with the scripted fake LLM."""

from __future__ import annotations

import importlib.util
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_runtime import fake_runtime, http_json  # noqa: E402
from result_records import MEDNAV_API_BASE, BUNDLE, ROOT, LLM_MODE_REAL, make_record, read_jsonl, utc_now, write_json, write_jsonl  # noqa: E402
from synthea_oracle import latest_observations  # noqa: E402

HERE = Path(__file__).resolve().parent
CONTRACT = BUNDLE / "04_contract"
INTEGRATION = BUNDLE / "05_integration"
SCRIPTS = BUNDLE / "09_robustness" / "scripts"
for folder in (CONTRACT, INTEGRATION, SCRIPTS):
    folder.mkdir(parents=True, exist_ok=True)

spec = importlib.util.spec_from_file_location("run_fake_query", HERE / "run_fake_query.py")
rq = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(rq)

FAKE = "fake"


def plan_response(resource_type: str = "Observation", code: str | None = None) -> dict[str, Any]:
    return {
        "when": "clinical EHR navigation planner",
        "behavior": "structured_tool_call",
        "name": "submit_plan",
        "arguments": {"plan": [{"resource_type": resource_type, "filter_code": code, "rationale": "Oracle-selected resource."}]},
    }


def fact_response(source_id: str, fact: str) -> dict[str, Any]:
    return {
        "when": "clinical EHR fact extractor",
        "behavior": "structured_tool_call",
        "name": "submit_facts",
        "arguments": {"facts": [{"fact": fact, "source_id": source_id, "source_type": "Observation"}]},
    }


def claim_response(claims: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "when": "clinical EHR navigator",
        "behavior": "prose_only",
        "content": json.dumps({"claims": claims}, ensure_ascii=False),
    }


def script(name: str, responses: list[dict[str, Any]]) -> str:
    path = SCRIPTS / name
    write_json(path, {"model": "fake-mednav-model", "responses": responses})
    return str(path)


SCRIPTS_BY_NAME = {
    "no_facts": script("no_facts.json", [
        plan_response(),
        {"when": "clinical EHR fact extractor", "behavior": "structured_tool_call", "name": "submit_facts", "arguments": {"facts": []}},
    ]),
    "synth_500": script("synth_500.json", [
        plan_response(),
        fact_response("obs-hba1c-001", "Hemoglobin A1c 7.1 % recorded 2026-10-01T09:00:00Z (LOINC 4548-4)."),
        {"when": "clinical EHR navigator", "behavior": "http_500"},
    ]),
    "text_json": script("text_json.json", [
        {"when": "clinical EHR navigation planner", "behavior": "text_json_tool_call", "name": "submit_plan", "arguments": {"plan": [{"resource_type": "Observation", "filter_code": None, "rationale": "Text fallback plan."}]}},
        {"when": "clinical EHR fact extractor", "behavior": "fenced_json_tool_call", "name": "submit_facts", "arguments": {"facts": [{"fact": "Hemoglobin A1c 7.1 % recorded 2026-10-01T09:00:00Z (LOINC 4548-4).", "source_id": "obs-hba1c-001", "source_type": "Observation"}]}},
        claim_response([
            {"text": "The latest Hemoglobin A1c value is 7.1 %", "fact_ids": ["fact-1"]},
            {"text": "The date was 2026-10-01T09:00:00Z", "fact_ids": ["fact-1"]},
        ]),
    ]),
    "prose_twice": script("prose_twice.json", [
        {"when": "clinical EHR navigation planner", "behavior": "prose_only", "content": "I cannot select resources."},
    ]),
    "truncation": script("truncation.json", [
        plan_response(),
        fact_response("obs-004-a1c-224", "Hemoglobin A1c 6.4 % recorded 2024-01-28T08:00:00Z (LOINC 4548-4)."),
        claim_response([
            {"text": "The reported Hemoglobin A1c value is 6.4 %", "fact_ids": ["fact-1"]},
            {"text": "The date was 2024-01-28T08:00:00Z", "fact_ids": ["fact-1"]},
        ]),
    ]),
}


def run_scenario(script_path: str, patient_id: str, question: str, *, use_proxy: bool = True) -> dict[str, Any]:
    with fake_runtime(
        script_name=script_path,
        llm_port=1235,
        fhir_proxy_port=8083,
        use_fhir_proxy=use_proxy,
    ) as runtime:
        rq.reset_fake(runtime["llm_port"])
        stream = rq.stream_query(runtime["api_base"], patient_id, question)
        log_path = runtime["llm_log"]
        stream["fake_llm_request_count"] = len(log_path.read_text(encoding="utf-8").splitlines()) if log_path.exists() else 0
        if "proxy_log" in runtime:
            proxy_path = runtime["proxy_log"]
            stream["fhir_proxy_entries"] = len(proxy_path.read_text(encoding="utf-8").splitlines()) if proxy_path.exists() else 0
        else:
            stream["fhir_proxy_entries"] = 0
    return stream


def result_of(stream: dict[str, Any]) -> dict[str, Any]:
    return stream.get("result") or {}


def with_meta(stream: dict[str, Any], patient_id: str, question: str) -> dict[str, Any]:
    return {**stream, "patient_id": patient_id, "question": question, "llm_mode": FAKE}


def rec(test_id: str, layer: str, title: str, status: str, expected: Any, observed: Any, evidence: list[str], notes: str = "") -> dict[str, Any]:
    return make_record(
        test_id, layer, title, status=status, llm_mode=FAKE,
        expected=expected, observed=observed, evidence=evidence,
        design_ref=f"Protocol layer {layer}", notes=notes,
    )


def main() -> None:
    contract_records: list[dict[str, Any]] = []
    integration_records: list[dict[str, Any]] = []

    openapi_path = CONTRACT / "openapi.json"
    if not openapi_path.exists():
        # Run B+: bundle has no Phase-0 export; export from the backend under test.
        status, exported = http_json(f"{MEDNAV_API_BASE}/openapi.json")
        if status == 200:
            write_json(openapi_path, exported)
    openapi = json.loads(openapi_path.read_text(encoding="utf-8"))
    openapi_ok = "openapi" in openapi and "paths" in openapi and "info" in openapi
    contract_records.append(make_record(
        "C-01", "contract", "OpenAPI document valid", status="pass" if openapi_ok else "fail",
        llm_mode="none", expected="OpenAPI 3.x with paths/info", observed={"version": openapi.get("openapi"), "paths": len(openapi.get("paths", {}))},
        evidence=["04_contract/openapi.json"], design_ref="Protocol §9 C-01",
    ))

    required = {"/api/health", "/api/config", "/api/patients", "/api/query", "/api/query/stream", "/api/runs"}
    present = set(openapi.get("paths", {}))
    missing = sorted(required - present)
    contract_records.append(make_record(
        "C-04", "contract", "Required endpoints exist", status="pass" if not missing else "fail",
        llm_mode="none", expected="All protocol C-04 endpoints present", observed={"present": sorted(present), "missing": missing},
        evidence=["04_contract/openapi.json", "01_inventory/deviation_register.md"], design_ref="Protocol §9 C-04",
        notes="Session/cancel/export endpoints are absent; see D-04/D-05.",
    ))

    patients_source = (ROOT / "backend" / "app" / "api" / "routes" / "patients.py").read_text(encoding="utf-8")
    contract_records.append(make_record(
        "C-05", "contract", "Patient context source is non-LLM", status="pass" if "llm" not in patients_source.lower() else "fail",
        llm_mode="none", expected="Patient Context endpoint does not call the LLM",
        observed="patients.py imports FHIR context/Client only; no llm reference", evidence=["backend/app/api/routes/patients.py"],
        design_ref="Protocol §9 C-05",
    ))

    happy = run_scenario("fake_happy.json", "pat-001", "What was the latest HbA1c and its date?")
    write_json(INTEGRATION / "I-05_happy_lab.stream.json", with_meta(happy, "pat-001", "What was the latest HbA1c and its date?"))
    events = happy["events"]
    framed = all(isinstance(e, dict) for e in events)
    # Raw SSE "id:" lines are counted by stream_query; the parsed data frames never contain them.
    has_id = happy.get("sse_id_lines", 0) > 0 or any("id:" in json.dumps(e) for e in events)
    contract_records.append(rec(
        "C-06", "contract", "SSE framing and headers", "pass" if happy["content_type"].startswith("text/event-stream") and framed and has_id else "fail",
        "text/event-stream, valid data frames, id: field",
        {"content_type": happy["content_type"], "events": len(events), "id_field_observed": has_id, "sse_id_lines": happy.get("sse_id_lines"), "heartbeat_observed": happy.get("sse_comment_lines", 0) > 0},
        ["05_integration/I-05_happy_lab.stream.json"], "No id:/heartbeat lines; see D-08.",
    ))
    contract_records.append(rec(
        "C-07", "contract", "SSE Last-Event-ID replay", "skip",
        "Replay or documented lack of support", "not supported; documented in deviation D-08",
        ["01_inventory/deviation_register.md"], "Skip recorded with reason; no app change.",
    ))

    # Validation, method handling, and a bounded substitute for schemathesis C-02.
    with fake_runtime(script_name="fake_happy.json", use_fhir_proxy=False):
        bad_payloads = [
            {"patient_id": "", "question": "x"},
            {"patient_id": 123, "question": "x"},
            {"patient_id": "pat-001", "question": ""},
            {"patient_id": "pat-001"},
            {"question": "x"},
        ]
        validation_results = []
        for payload in bad_payloads:
            status, body = http_json(f"{MEDNAV_API_BASE}/api/query", method="POST", payload=payload)
            validation_results.append({"payload": payload, "status": status, "detail_type": type(body.get("detail", None)).__name__ if isinstance(body, dict) else None})
        method_status, _ = http_json(f"{MEDNAV_API_BASE}/api/query")
        fuzz = []
        for index in range(500):
            endpoint = ["/api/patients?limit=abc", "/api/config?x=1", "/api/query/stream"][index % 3]
            payload = bad_payloads[index % len(bad_payloads)]
            status, body = http_json(f"{MEDNAV_API_BASE}{endpoint}", method="POST" if endpoint.endswith("stream") else "GET", payload=payload if endpoint.endswith("stream") else None, timeout=5)
            fuzz.append({"endpoint": endpoint, "status": status, "body_is_dict": isinstance(body, dict)})
    write_json(CONTRACT / "C-11_request_validation.json", {"cases": validation_results, "method_get_query": method_status})
    write_json(CONTRACT / "C-02_fuzz_summary.json", {"cases": len(fuzz), "status_counts": {str(s): sum(1 for f in fuzz if f["status"] == s) for s in sorted({f["status"] for f in fuzz})}, "5xx": sum(1 for f in fuzz if f["status"] >= 500)})
    contract_records.append(make_record(
        "C-11", "contract", "Request validation", status="pass" if all(r["status"] == 422 for r in validation_results) else "fail",
        llm_mode="none", expected="422 with field errors", observed=validation_results,
        evidence=["04_contract/C-11_request_validation.json"], design_ref="Protocol §9 C-11",
    ))
    contract_records.append(make_record(
        "C-12", "contract", "Unsupported HTTP method", status="pass" if method_status == 405 else "fail",
        llm_mode="none", expected="405 for GET /api/query", observed={"status": method_status},
        evidence=["04_contract/C-11_request_validation.json"], design_ref="Protocol §9 C-12",
    ))
    fuzz_5xx = sum(1 for f in fuzz if f["status"] >= 500)
    contract_records.append(make_record(
        "C-02", "contract", "Bounded input fuzz (schemathesis substitute)", status="pass" if fuzz_5xx == 0 else "fail",
        llm_mode="none", expected="500 input cases cause no 5xx", observed={"cases": len(fuzz), "5xx": fuzz_5xx},
        evidence=["04_contract/C-02_fuzz_summary.json"], design_ref="Protocol §9 C-02",
        notes=" schemathesis was not installable; custom bounded fuzz used instead.",
    ))
    for test_id, reason in {
        "C-03": "Error shape consistency not exhaustively measured.",
        "C-08": "Client disconnect cleanup not measured (no browser instrumentation).",
        "C-09": "Concurrent-session isolation not fully measured.",
        "C-10": "100 KB/emoji/null-byte cases not measured; bounded fuzz substituted.",
        "C-13": "Trailing-slash/CORS behavior covered by privacy layer.",
        "C-14": "Generated TS types unavailable; manual diff not measurable.",
    }.items():
        contract_records.append(make_record(test_id, "contract", f"Not measured: {test_id}", status="skip", llm_mode="none", expected="Protocol check executed", observed=reason, evidence=[], design_ref=f"Protocol §9 {test_id}", notes=reason))

    # Integration scenarios.
    oracle_latest = latest_observations("pat-001", code="4548-4", limit=1)[0]
    oracle_value = oracle_latest["values"][0]["value"]
    oracle_date = oracle_latest["time"]
    r = result_of(happy)
    happy_ok = (
        r.get("answer_state") == "grounded"
        and str(oracle_value) in str(r.get("final_answer"))
        and str(oracle_date)[:10] in str(r.get("final_answer"))
        and any(s.get("resource_id") == "obs-hba1c-001" for s in r.get("sources", []))
    )
    integration_records = []
    integration_records.append(make_record(
        "I-05", "integration", "Fake LLM happy path matches oracle", status="pass" if happy_ok else "fail", llm_mode=FAKE,
        expected={"value": oracle_value, "date": oracle_date, "source": "obs-hba1c-001"},
        observed={"answer_state": r.get("answer_state"), "answer": r.get("final_answer"), "sources": r.get("sources")},
        evidence=["05_integration/I-05_happy_lab.stream.json", "tests/fixtures/synthea/patient_pat_001_bundle.json"],
        design_ref="Protocol §10 I-05",
    ))

    # Since Run C the router answers "latest HbA1c" in code with no model call, so the
    # model-failure scenarios below use an open question that still reaches the model.
    # Since Run C typed resources become facts in code, so "no facts" now comes from a
    # record type the patient does not have (pat-001 has no AllergyIntolerance).
    no_facts = run_scenario(SCRIPTS_BY_NAME["no_facts"], "pat-001", "What allergies are recorded for this patient?")
    write_json(INTEGRATION / "I-07_no_facts.stream.json", with_meta(no_facts, "pat-001", "What allergies are recorded for this patient?"))
    nf = result_of(no_facts)
    integration_records.append(make_record(
        "I-07", "integration", "Empty facts route to no_data without synthesis", status="pass" if nf.get("answer_state") == "no_data" and no_facts["fake_llm_request_count"] <= 2 else "fail", llm_mode=FAKE,
        expected="no_data, <=2 LLM calls", observed={"answer_state": nf.get("answer_state"), "llm_calls": no_facts["fake_llm_request_count"], "answer": nf.get("final_answer")},
        evidence=["05_integration/I-07_no_facts.stream.json"], design_ref="Protocol §10 I-07",
    ))

    synth_fail = run_scenario(SCRIPTS_BY_NAME["synth_500"], "pat-001", "Give an overview of the HbA1c results.")
    write_json(INTEGRATION / "I-08_synthesis_error.stream.json", with_meta(synth_fail, "pat-001", "Give an overview of the HbA1c results."))
    sf = result_of(synth_fail)
    integration_records.append(make_record(
        "I-08", "integration", "Synthesis error has distinct terminal", status="pass" if sf.get("answer_state") == "synthesis_failed" else "fail", llm_mode=FAKE,
        expected="synthesis_failed with raw facts", observed={"answer_state": sf.get("answer_state"), "answer": sf.get("final_answer")},
        evidence=["05_integration/I-08_synthesis_error.stream.json"], design_ref="Protocol §10 I-08",
    ))

    text_json = run_scenario(SCRIPTS_BY_NAME["text_json"], "pat-001", "What was the latest HbA1c?")
    write_json(INTEGRATION / "I-10_text_json.stream.json", with_meta(text_json, "pat-001", "What was the latest HbA1c?"))
    tj = result_of(text_json)
    integration_records.append(make_record(
        "I-10", "integration", "Text/fenced JSON tool calls complete run", status="pass" if tj.get("answer_state") == "grounded" else "fail", llm_mode=FAKE,
        expected="grounded via fallback parser", observed={"answer_state": tj.get("answer_state"), "answer": tj.get("final_answer")},
        evidence=["05_integration/I-10_text_json.stream.json"], design_ref="Protocol §10 I-10",
    ))

    prose = run_scenario(SCRIPTS_BY_NAME["prose_twice"], "pat-001", "Give an overview of the HbA1c results.")
    write_json(INTEGRATION / "I-11_prose_twice.stream.json", with_meta(prose, "pat-001", "Give an overview of the HbA1c results."))
    pr = result_of(prose)
    # Since Run B (fix window 1) an unparseable planner is a model failure and ends
    # synthesis_failed with "not the same as no data" wording; it is never reported
    # as clarify or no_data. Two resilient attempts, each with one client-level
    # re-ask, bound the calls at 4. Clarify now comes from the scope screen.
    i11_ok = (
        pr.get("answer_state") == "synthesis_failed"
        and prose["fake_llm_request_count"] <= 4
        and "not the same as" in str(pr.get("final_answer") or "")
    )
    integration_records.append(make_record(
        "I-11", "integration", "Planner unparseable twice routes to synthesis_failed (not no_data/clarify)", status="pass" if i11_ok else "fail", llm_mode=FAKE,
        expected="synthesis_failed, 'not the same as no data' copy, <=4 LLM calls", observed={"answer_state": pr.get("answer_state"), "llm_calls": prose["fake_llm_request_count"], "answer": pr.get("final_answer")},
        evidence=["05_integration/I-11_prose_twice.stream.json"], design_ref="Protocol §10 I-11; PROJECT_STATE fix window 1",
    ))

    vague = run_scenario(SCRIPTS_BY_NAME["prose_twice"], "pat-001", "Tell me something")
    write_json(INTEGRATION / "I-11b_scope_clarify.stream.json", with_meta(vague, "pat-001", "Tell me something"))
    vg = result_of(vague)
    integration_records.append(make_record(
        "I-11b", "integration", "Ambiguous question is screened to clarify with no model call", status="pass" if vg.get("answer_state") == "pending" and vague["fake_llm_request_count"] == 0 else "fail", llm_mode=FAKE,
        expected="pending, 0 LLM calls", observed={"answer_state": vg.get("answer_state"), "llm_calls": vague["fake_llm_request_count"], "answer": vg.get("final_answer")},
        evidence=["05_integration/I-11b_scope_clarify.stream.json"], design_ref="backend/app/agent/guards.py",
    ))

    trunc = run_scenario(SCRIPTS_BY_NAME["truncation"], "pat-004", "What was the latest HbA1c?")
    write_json(INTEGRATION / "I-13_truncation.stream.json", with_meta(trunc, "pat-004", "What was the latest HbA1c?"))
    tr = result_of(trunc)
    notes = tr.get("truncation_notes") or []
    integration_records.append(make_record(
        "I-13", "integration", "Truncation fixture reports partial coverage", status="pass" if tr.get("answer_state") == "grounded" and notes else "fail", llm_mode=FAKE,
        expected="grounded with truncation note", observed={"answer_state": tr.get("answer_state"), "notes": notes, "answer": tr.get("final_answer")},
        evidence=["05_integration/I-13_truncation.stream.json"], design_ref="Protocol §10 I-13",
    ))

    deterministic_answers: list[str] = []
    for index in range(10):
        run = run_scenario("fake_happy.json", "pat-001", "What was the latest HbA1c and its date?")
        deterministic_answers.append(str(result_of(run).get("final_answer")))
    distinct = sorted(set(deterministic_answers))
    integration_records.append(make_record(
        "I-15", "integration", "Ten fake-LLM runs are byte-identical", status="pass" if len(distinct) == 1 else "fail", llm_mode=FAKE,
        expected="1 distinct final answer", observed={"distinct": len(distinct), "answers": distinct},
        evidence=["05_integration/I-05_happy_lab.stream.json"], design_ref="Protocol §10 I-15",
    ))

    integration_records.append(make_record(
        "I-01", "integration", "Compose cold start with fixture load", status="skip", llm_mode="none",
        expected="Fresh HAPI container loaded from fixtures", observed="Docker daemon unavailable; Maven starter used; fixture PUT load verified separately",
        evidence=["05_integration/fixture_load.json"], design_ref="Protocol §10 I-01", notes="See D-01.",
    ))
    for test_id, reason in {
        "I-02": "HAPI stop mid-query not exercised in fake-LLM pass.",
        "I-03": "HAPI latency injection not implemented.",
        "I-04": "Fresh-container persistence behavior not measured.",
        "I-06": "Plan-with-absent-type scenario not scripted in this pass.",
        "I-09": "Partial plan timeout not scripted in this pass.",
        "I-12": "Undeclared tool behavior covered in robustness layer, not integration run.",
        "I-14": "Unicode round-trip not measured.",
        "I-16": "Hot reload between two fake endpoints not measured.",
        "I-17": "Settings probe UI payload covered by config endpoint, not measured here.",
        "I-18": "Real-LLM reference queries deferred to post-checkpoint phase.",
    }.items():
        integration_records.append(make_record(test_id, "integration", f"Not measured: {test_id}", status="skip", llm_mode="none", expected="Protocol check executed", observed=reason, evidence=[], design_ref=f"Protocol §10 {test_id}", notes=reason))

    # Keep records other scripts (e.g. run_planner_extraction G-*) already wrote.
    own_ids = {r["test_id"] for r in integration_records}
    foreign = [r for r in read_jsonl(INTEGRATION / "results.jsonl") if r.get("test_id") not in own_ids] if (INTEGRATION / "results.jsonl").exists() else []
    write_jsonl(CONTRACT / "results.jsonl", contract_records)
    write_jsonl(INTEGRATION / "results.jsonl", integration_records + foreign)
    print(json.dumps({
        "contract": {s: sum(1 for r in contract_records if r["status"] == s) for s in ("pass", "fail", "skip", "error")},
        "integration": {s: sum(1 for r in integration_records if r["status"] == s) for s in ("pass", "fail", "skip", "error")},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
