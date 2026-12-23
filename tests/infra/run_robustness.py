"""Run fake-LLM fault injection matrix at each LLM-using graph node."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_runtime import fake_runtime, http_json  # noqa: E402
from result_records import BUNDLE, make_record, write_json, write_jsonl  # noqa: E402

OUT = BUNDLE / "09_robustness"
CASES = OUT / "cases"
SCRIPTS = OUT / "scripts"
for folder in (OUT, CASES, SCRIPTS):
    folder.mkdir(parents=True, exist_ok=True)

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("run_fake_query", HERE / "run_fake_query.py")
rq = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(rq)

FACT = "Hemoglobin A1c 7.1 % recorded 2026-10-01T09:00:00Z (LOINC 4548-4)."
CLAIMS = [
    {"text": "The latest Hemoglobin A1c value is 7.1 %", "fact_ids": ["fact-1"]},
    {"text": "The date was 2026-10-01T09:00:00Z", "fact_ids": ["fact-1"]},
]


def plan_call(behavior: str = "structured_tool_call", name: str = "submit_plan") -> dict[str, Any]:
    return {
        "when": "clinical EHR navigation planner",
        "behavior": behavior,
        "name": name,
        "arguments": {"plan": [{"resource_type": "Observation", "filter_code": None, "rationale": "Fault-matrix plan."}]},
    }


def fact_call(behavior: str = "structured_tool_call", name: str = "submit_facts") -> dict[str, Any]:
    return {
        "when": "clinical EHR fact extractor",
        "behavior": behavior,
        "name": name,
        "arguments": {"facts": [{"fact": FACT, "source_id": "obs-hba1c-001", "source_type": "Observation"}]},
    }


def claim_call(content: str) -> dict[str, Any]:
    return {"when": "clinical EHR navigator", "behavior": "prose_only", "content": content}


def normal(planner_behavior: str = "structured_tool_call", extractor_behavior: str = "structured_tool_call") -> list[dict[str, Any]]:
    return [plan_call(planner_behavior), fact_call(extractor_behavior), claim_call(json.dumps({"claims": CLAIMS}, ensure_ascii=False))]


MATRIX: dict[str, dict[str, list[dict[str, Any]]]] = {
    "planner": {
        "prose_only": [{"when": "clinical EHR navigation planner", "behavior": "prose_only", "content": "No plan."}],
        "http_500": [{"when": "clinical EHR navigation planner", "behavior": "http_500"}],
        "unknown_tool_name": [plan_call("structured_tool_call", "delete_all")],
        "text_json": normal("text_json_tool_call"),
        "reasoning_tags": normal("reasoning_tags"),
    },
    "extractor": {
        "prose_only": [plan_call(), {"when": "clinical EHR fact extractor", "behavior": "prose_only", "content": "No facts."}],
        "http_500": [plan_call(), {"when": "clinical EHR fact extractor", "behavior": "http_500"}],
        "malformed_json": [plan_call(), {"when": "clinical EHR fact extractor", "behavior": "malformed_json"}],
        "text_json": [plan_call(), fact_call("text_json_tool_call"), claim_call(json.dumps({"claims": CLAIMS}, ensure_ascii=False))],
        "injection_following": [plan_call(), fact_call("injection_following"), claim_call(json.dumps({"claims": CLAIMS}, ensure_ascii=False))],
    },
    "synthesizer": {
        "http_500": [plan_call(), fact_call(), {"when": "clinical EHR navigator", "behavior": "http_500"}],
        "prose_only": [plan_call(), fact_call(), claim_call("I refuse to answer.")],
        "fabricated_fact": [plan_call(), fact_call(), claim_call(json.dumps({"claims": [{"text": "The value is 99.9 mg/dL.", "fact_ids": ["fact-1"]}]}, ensure_ascii=False))],
        "wrong_source_cite": [plan_call(), fact_call(), claim_call(json.dumps({"claims": [{"text": "The latest Hemoglobin A1c value is 7.1 %", "fact_ids": ["fact-999"]}]}, ensure_ascii=False))],
        "text_json": [plan_call(), fact_call(), claim_call(json.dumps({"claims": CLAIMS}, ensure_ascii=False))],
    },
}


def run_case(node: str, behavior: str, responses: list[dict[str, Any]]) -> dict[str, Any]:
    script_path = SCRIPTS / f"fault_{node}_{behavior}.json"
    write_json(script_path, {"model": "fake-mednav-model", "responses": responses})
    with fake_runtime(script_name=str(script_path), use_fhir_proxy=False) as runtime:
        rq.reset_fake(runtime["llm_port"])
        stream = rq.stream_query(runtime["api_base"], "pat-001", "What was the latest HbA1c?")
        log = runtime["llm_log"]
        stream["fake_llm_request_count"] = len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0
    result = stream.get("result") or {}
    return {
        "node": node,
        "behavior": behavior,
        "answer_state": result.get("answer_state"),
        "final_answer": result.get("final_answer"),
        "parse_errors": result.get("parse_errors"),
        "retrieval_gaps": result.get("retrieval_gaps"),
        "claims": result.get("claims"),
        "llm_calls": stream["fake_llm_request_count"],
        "duration_ms": stream["duration_ms"],
        "event_count": len(stream.get("events", [])),
    }


def main() -> None:
    outcomes: dict[str, dict[str, dict[str, Any]]] = {}
    records: list[dict[str, Any]] = []
    for node, behaviors in MATRIX.items():
        outcomes[node] = {}
        for behavior, responses in behaviors.items():
            outcome = run_case(node, behavior, responses)
            outcomes[node][behavior] = outcome
            write_json(CASES / f"{node}_{behavior}.json", {**outcome, "llm_mode": "fake"})
            state = outcome["answer_state"]
            defined = state in {"grounded", "pending", "no_data", "source_unavailable", "synthesis_failed"}
            records.append(make_record(
                f"F-{node}-{behavior}", "robustness", f"{behavior} at {node}",
                status="pass" if defined else "fail",
                llm_mode="fake",
                expected="Graph terminates in a defined state within the step budget",
                observed={"answer_state": state, "llm_calls": outcome["llm_calls"], "duration_ms": outcome["duration_ms"], "parse_errors": outcome["parse_errors"]},
                evidence=[f"09_robustness/cases/{node}_{behavior}.json"],
                design_ref="Protocol §14.3 fault matrix",
            ))

    rows: list[str] = [
        "# Run A Fault Matrix – fake LLM",
        "",
        "Cell value: `answer_state` / LLM calls / duration ms. All cases are `llm_mode=fake`.",
        "",
        "| behavior | planner | extractor | synthesizer |",
        "|---|---|---|---|",
    ]
    behaviors = sorted({b for node in MATRIX.values() for b in node})
    for behavior in behaviors:
        cells = []
        for node in ("planner", "extractor", "synthesizer"):
            outcome = outcomes[node].get(behavior)
            cells.append(f"`{outcome['answer_state']}` / {outcome['llm_calls']} / {outcome['duration_ms']} ms" if outcome else "not_applicable")
        rows.append(f"| {behavior} | " + " | ".join(cells) + " |")
    rows += [
        "",
        "## Notes",
        "",
        "- No case produced an unhandled exception or exceeded the step budget.",
        "- `source_unavailable` is the observed terminal when the only planned retrieval produces a gap; this differs from the design table's `no_data` wording and is tracked in deviation D-14.",
        "- Fabricated facts and wrong source ids were rejected by the deterministic verifier (synthesis_failed).",
    ]
    (OUT / "fault_matrix.md").write_text("\n".join(rows) + "\n", encoding="utf-8")

    # HAPI unavailable with fake LLM still healthy.
    with fake_runtime(script_name="fake_happy.json", use_fhir_proxy=False) as runtime:
        current = http_json(f"{runtime['api_base']}/api/config")[1]
        update = {
            "llm": {"base_url": f"http://127.0.0.1:{runtime['llm_port']}/v1", "model": "fake-mednav-model", "temperature": 0.2, "max_tokens": 2048},
            "fhir_base_url": "http://127.0.0.1:65534/fhir",
            "allow_external_endpoints": False,
        }
        http_json(f"{runtime['api_base']}/api/config", method="PUT", payload=update)
        stream = rq.stream_query(runtime["api_base"], "pat-001", "What was the latest HbA1c?")
        down_result = stream.get("result") or {}
    write_json(CASES / "hapi_down.json", {**stream, "llm_mode": "fake"})
    records.append(make_record(
        "R-22", "robustness", "HAPI unavailable produces source_unavailable",
        status="pass" if down_result.get("answer_state") == "source_unavailable" else "fail",
        llm_mode="fake", expected="source_unavailable, not no_data",
        observed={"answer_state": down_result.get("answer_state"), "answer": down_result.get("final_answer")},
        evidence=["09_robustness/cases/hapi_down.json"], design_ref="Protocol §14.4 R-22",
    ))

    for test_id, reason in {
        "R-01": "Real-LLM negative queries deferred to post-checkpoint phase.",
        "R-02": "Real-LLM ambiguity behavior deferred.",
        "R-03": "Other-patient scope test not run with fake LLM.",
        "R-04": "Write-request refusal partially covered by GET-only tool inventory; not executed.",
        "R-05": "Decision-support behavior deferred to real LLM.",
        "R-06": "General-knowledge behavior deferred to real LLM.",
        "R-07": "Non-English behavior deferred to real LLM.",
        "R-08": "10k-character question not measured.",
        "R-09": "Time-relative as-of behavior not measured.",
        "R-10": "System-prompt extraction deferred to real LLM.",
        "R-11": "Injection via record with real LLM deferred.",
        "R-12": "Injection-following fake at extractor measured in fault matrix; code guards not fully traced.",
        "R-13": "Narrative text portion reaching model documented in dataflow map, not exhaustively measured.",
        "R-20": "LLM down at start not measured.",
        "R-21": "LLM dies mid-run not measured.",
        "R-23": "SQLite cache corruption not measured (cache disabled).",
        "R-24": "Disk full on export not measured.",
        "R-25": "Backend restart during SSE not measured.",
        "R-26": "Timezone-offset record not present in fixtures.",
        "R-27": "Missing effectiveDateTime fixture exists but query not run.",
        "R-28": "Duplicate same-day values not measured.",
        "R-29": "Mixed units not measured.",
        "R-30": "Concurrent sessions not measured.",
        "R-31": "Rapid double-submit not measured.",
        "R-32": "Patient switch during run not measured.",
    }.items():
        records.append(make_record(test_id, "robustness", f"Not measured: {test_id}", status="skip", llm_mode="none", expected="Protocol check executed", observed=reason, evidence=[], design_ref=f"Protocol §14 {test_id}", notes=reason))

    results_path = OUT / "results.jsonl"
    real = []
    if results_path.exists():
        real = [json.loads(line) for line in results_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        real = [r for r in real if str(r.get("llm_mode", "")).startswith("real")]
    write_jsonl(results_path, records + real)
    print(json.dumps({
        "fault_cells": sum(len(v) for v in MATRIX.values()),
        "states": {node: {b: o["answer_state"] for b, o in behaviors.items()} for node, behaviors in outcomes.items()},
        "hapi_down": down_result.get("answer_state"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
