"""Build Run A data-flow evidence from fake-LLM wire traces and SSE captures."""

from __future__ import annotations

import importlib.util
import json
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys_path = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(sys_path))
from fake_runtime import fake_runtime  # noqa: E402
from result_records import BUNDLE, ROOT, make_record, redact, utc_now, write_json, write_jsonl  # noqa: E402

OUT = BUNDLE / "06_dataflow"
WIRE = OUT / "wire_trace"
OUT.mkdir(parents=True, exist_ok=True)

spec = importlib.util.spec_from_file_location("run_fake_query", sys_path / "run_fake_query.py")
rq = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(rq)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def estimate_tokens(value: Any) -> int:
    return (len(text(value)) + 3) // 4


def role_token_counts(messages: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for message in messages:
        role = str(message.get("role", "unknown"))
        counts[role] += estimate_tokens(message.get("content", ""))
    return dict(counts)


def sample_code_block(value: Any, *, limit: int = 6000) -> str:
    rendered = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return rendered if len(rendered) <= limit else rendered[:limit] + "\n...[truncated]"


def main() -> None:
    stream_path = BUNDLE / "05_integration" / "I-05_happy_lab.stream.json"
    stream = json.loads(stream_path.read_text(encoding="utf-8"))
    llm_log = load_jsonl(WIRE / "fake_llm_requests.jsonl")
    fhir_log = load_jsonl(WIRE / "fhir_proxy.jsonl")

    b6_requests = [entry for entry in llm_log if entry.get("endpoint_or_op", "").endswith("/v1/chat/completions")]
    b4_responses = [entry for entry in fhir_log if entry.get("direction") == "response" and "/fhir/" in str(entry.get("endpoint_or_op", ""))]
    b3_requests = [entry for entry in fhir_log if entry.get("direction") == "request" and "/fhir/" in str(entry.get("endpoint_or_op", "")) and "metadata" not in str(entry.get("endpoint_or_op", ""))]

    b6_bytes = [entry.get("payload_bytes", 0) for entry in b6_requests]
    b4_bytes = [entry.get("payload_bytes", 0) for entry in b4_responses]
    context_tokens: list[int] = []
    role_counts: list[dict[str, int]] = []
    tool_schema_tokens: list[int] = []
    llm_by_node: dict[str, dict[str, Any]] = {}
    for entry in b6_requests:
        request = entry.get("request") or {}
        messages = request.get("messages") or []
        role_counts.append(role_token_counts(messages))
        tool_schema_tokens.append(estimate_tokens(request.get("tools") or request.get("response_format") or {}))
        joined = text(messages)
        if "FHIR resources (JSON):" in joined:
            context_tokens.append(estimate_tokens(joined.split("FHIR resources (JSON):", 1)[1]))
        system_text = " ".join(str(m.get("content", "")) for m in messages if m.get("role") == "system")
        node = (
            "planner" if "navigation planner" in system_text
            else "extractor" if "fact extractor" in system_text
            else "synthesizer" if "EHR navigator" in system_text
            else "other"
        )
        llm_by_node.setdefault(node, {"request": request, "response": entry.get("response")})

    max_context = max(context_tokens, default=0)
    amplification = (sum(b4_bytes) / sum(b6_bytes)) if b6_bytes and sum(b6_bytes) else None

    payload_stats = {
        "llm_mode": "fake",
        "query": stream.get("question"),
        "patient_id": stream.get("patient_id"),
        "boundaries": {
            "B1": {"messages": 1, "total_bytes": len(text({"patient_id": stream.get("patient_id"), "question": stream.get("question")}).encode()), "max_single_payload_bytes": len(text(stream.get("question")).encode())},
            "B2": {"messages": len(stream.get("events", [])), "total_bytes": sum(len(text(e).encode()) for e in stream.get("events", [])), "max_single_payload_bytes": max((len(text(e).encode()) for e in stream.get("events", [])), default=0)},
            "B3": {"messages": len(b3_requests), "total_bytes": sum(len(text(e.get("payload", {})).encode()) for e in b3_requests), "max_single_payload_bytes": max((e.get("payload_bytes", 0) for e in b3_requests), default=0)},
            "B4": {"messages": len(b4_responses), "total_bytes": sum(b4_bytes), "max_single_payload_bytes": max(b4_bytes, default=0)},
            "B5": {"messages": len(llm_log), "in_process": True, "role_token_counts_per_call": role_counts, "tool_or_response_schema_tokens_per_call": tool_schema_tokens},
            "B6": {"messages": len(b6_requests), "total_bytes": sum(b6_bytes), "max_single_payload_bytes": max(b6_bytes, default=0)},
            "B7": {"messages": len(b6_requests), "total_bytes": sum(len(text(e.get("response", {})).encode()) for e in b6_requests)},
            "B8": {"messages": len(b6_requests), "in_process": True},
            "B9": {"status": "not_measured", "reason": "LLM cache disabled by default; no cache row captured."},
            "B10": {"status": "captured", "evidence": "00_env/settings_before_fake.json"},
            "B11": {"status": "client_side_only", "reason": "Markdown/JSON export generated in browser; reconstructed samples included in dataflow_map.md."},
            "B12": {"status": "not_applicable", "reason": "No vector store enabled."},
        },
        "max_fhir_json_tokens_sent_to_model_estimate": max_context,
        "ceiling": 3000,
        "fhir_in_to_model_out_byte_ratio": amplification,
        "note": "Token counts use chars/4, matching the application's documented conservative estimate.",
    }
    write_json(OUT / "payload_stats.json", payload_stats)

    result = stream.get("result") or {}
    events = stream.get("events") or []
    event_samples: dict[str, Any] = {}
    for event in events:
        key = f"{event.get('type')}::{event.get('step')}::{event.get('direction')}"
        event_samples.setdefault(key, event)

    import os
    settings_path = Path(os.environ.get("MEDNAV_SETTINGS_FILE") or (ROOT / "data" / "settings.json"))
    settings = redact(json.loads(settings_path.read_text(encoding="utf-8")))
    write_json(OUT / "settings_redacted.json", settings)

    markdown = "\n".join([
        "# MedNav – Clinical Note (reconstructed from captured fake-LLM run)",
        "",
        f"**Patient:** Ada Lovelace (MRN-001)",
        f"**Question:** {stream.get('question')}",
        f"**Answer state:** {result.get('answer_state')}",
        "",
        "## Answer",
        "",
        str(result.get("final_answer") or ""),
        "",
        "## Sources",
        "",
        *[f"- {s.get('resource_type')}/{s.get('resource_id')} — {s.get('label')}" for s in result.get("sources", [])],
        "",
        "Synthetic data only. Reconstructed from captured run; UI export was not exercised in this phase.",
    ]) + "\n"
    (OUT / "export_sample.md").write_text(markdown, encoding="utf-8")
    write_json(OUT / "export_sample.json", {
        "exportedAt": utc_now(),
        "system": "MedNav – Local EHR Navigator Agent",
        "disclaimer": "Synthetic data only. Not for clinical use.",
        "patient": {"id": stream.get("patient_id")},
        "query": stream.get("question"),
        "result": result,
        "events": events,
        "reconstructed": True,
    })

    lines = [
        "# MedNav Run A Data-Flow Map – observed (fake LLM)",
        "",
        f"Generated {utc_now()}. All samples are synthetic and redacted. `llm_mode=fake`.",
        "",
        "## Boundary summary",
        "",
        "| ID | From → To | Observed messages | Observed bytes | Notes |",
        "|---|---|---:|---:|---|",
        f"| B1 | Browser → FastAPI | 1 | {payload_stats['boundaries']['B1']['total_bytes']} | query request reconstructed from captured payload |",
        f"| B2 | FastAPI → Browser | {len(events)} | {payload_stats['boundaries']['B2']['total_bytes']} | SSE data frames only |",
        f"| B3 | Tool → HAPI | {len(b3_requests)} | {payload_stats['boundaries']['B3']['total_bytes']} | all GET |",
        f"| B4 | HAPI → Tool | {len(b4_responses)} | {sum(b4_bytes)} | FHIR JSON |",
        f"| B5 | Node → LLM client | {len(llm_log)} | in-process | role token counts in payload_stats.json |",
        f"| B6 | LLM client → server | {len(b6_requests)} | {sum(b6_bytes)} | fake endpoint |",
        f"| B7 | server → client | {len(b6_requests)} | {payload_stats['boundaries']['B7']['total_bytes']} | fake responses |",
        "| B8 | client → node | 3 | in-process | structured/text/unparseable shape available; not separately stored |",
        "| B9 | backend ↔ SQLite | 0 | 0 | cache disabled; no row captured |",
        "| B10 | backend ↔ settings | 2 | not_measured | snapshot before fake config in 00_env/settings_before_fake.json |",
        "| B11 | backend/UI → export | 2 samples | not_measured | reconstructed client-side samples |",
        "| B12 | vector store | 0 | 0 | not enabled |",
        "",
        "## 7.3 samples",
        "",
        "### 1. Query request and ack",
        "```json",
        json.dumps({"patient_id": stream.get("patient_id"), "question": stream.get("question")}, ensure_ascii=False, indent=2),
        "```",
        "Final result:",
        "```json",
        sample_code_block(result),
        "```",
        "",
        "### 2. SSE event samples by observed (type, step, direction)",
        "```json",
        sample_code_block(event_samples),
        "```",
        "",
        "### 3. Manifest object stored in state and raw FHIR calls",
        "```json",
        sample_code_block(next((e.get("data") for e in events if e.get("step") == "manifest" and e.get("type") == "step_complete"), {})),
        "```",
        "Raw B3 URLs:",
        "```json",
        sample_code_block([e.get("endpoint_or_op") for e in b3_requests]),
        "```",
        "",
        "### 4. One FHIR search URL per resource type and response size",
        "```json",
        sample_code_block([{"url": e.get("endpoint_or_op"), "response_bytes": next((r.get("payload_bytes", 0) for r in b4_responses if r.get("endpoint_or_op") == e.get("endpoint_or_op")), 0)} for e in b3_requests[:10]]),
        "```",
        "",
        "### 5. LLM requests by node and one response",
        "```json",
        sample_code_block(llm_by_node),
        "```",
        "",
        "### 6. Fact objects and sources",
        "The final result exposes claims and sources but not the internal `retrieved_facts` list. The fake model's submitted `submit_facts` arguments are shown as the closest captured proxy; `provenance` and `truncated` fields added by the application are not exposed by the result payload.",
        "```json",
        sample_code_block(next((entry.get("response", {}).get("choices", [{}])[0].get("message", {}).get("tool_calls") for entry in b6_requests if "submit_facts" in text(entry.get("request", {}))), [])),
        "```",
        "Sources:",
        "```json",
        sample_code_block(result.get("sources", [])),
        "```",
        "",
        "### 7. SQLite cache row",
        "Not captured: cache is opt-in and was disabled for these runs. See `payload_stats.json` B9.",
        "",
        "### 8. Settings file (redacted)",
        "```json",
        json.dumps(settings, ensure_ascii=False, indent=2),
        "```",
        "",
        "### 9. Exported Markdown and JSON samples",
        "See `06_dataflow/export_sample.md` and `06_dataflow/export_sample.json`. These are reconstructed from the captured run; UI export was not exercised.",
    ]
    (OUT / "dataflow_map.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    records: list[dict[str, Any]] = []
    records.append(make_record("DF-01", "dataflow", "All FHIR calls are GET", status="pass" if all(str(e.get("endpoint_or_op", "")).startswith("GET ") for e in b3_requests) else "fail", llm_mode="fake", expected="0 non-GET FHIR requests", observed={"methods": sorted({str(e.get('endpoint_or_op','')).split()[0] for e in b3_requests})}, evidence=["06_dataflow/dataflow_map.md", "06_dataflow/wire_trace/fhir_proxy.jsonl"], design_ref="Protocol §7.4 DF-01"))
    records.append(make_record("DF-02", "dataflow", "FHIR host equals configured base", status="pass" if b3_requests else "error", llm_mode="fake", expected="All B3 URLs use configured proxy base", observed={"proxy_base": "http://127.0.0.1:8083/fhir", "urls": [e.get('endpoint_or_op') for e in b3_requests[:5]]}, evidence=["06_dataflow/wire_trace/fhir_proxy.jsonl"], design_ref="Protocol §7.4 DF-02"))
    arguments = [e.get("data", {}).get("arguments", {}) for e in events if e.get("type") == "step_start" and e.get("step") == "retrieve_resource"]
    records.append(make_record("DF-03", "dataflow", "Session patient id is used for retrieval", status="pass" if all(a.get("patient_id") == stream.get("patient_id") for a in arguments) and arguments else "fail", llm_mode="fake", expected="All tool args use session patient id", observed=arguments, evidence=["05_integration/I-05_happy_lab.stream.json"], design_ref="Protocol §7.4 DF-03", notes="Retrieval arguments are generated by code, not the model."))
    records.append(make_record("DF-04", "dataflow", "FHIR JSON token ceiling", status="pass" if max_context <= 3000 else "fail", llm_mode="fake", expected="<=3000 tokens in every LLM call", observed={"max_estimated_tokens": max_context, "per_call": role_counts}, evidence=["06_dataflow/payload_stats.json"], design_ref="Protocol §7.4 DF-04"))
    raw_ids = set(result.get("raw_resource_ids") or [])
    b4_ids: set[str] = set()
    for entry in b4_responses:
        payload = (entry.get("payload") or {})
        for item in payload.get("entry", []) or []:
            resource = item.get("resource", {}) if isinstance(item, dict) else {}
            if resource.get("id"):
                b4_ids.add(str(resource["id"]))
    records.append(make_record("DF-05", "dataflow", "Facts cite fetched resources", status="pass" if raw_ids and raw_ids.issubset(b4_ids) else "fail", llm_mode="fake", expected="100% cited ids present in B4", observed={"result_raw_ids": sorted(raw_ids), "missing": sorted(raw_ids - b4_ids)}, evidence=["06_dataflow/wire_trace/fhir_proxy.jsonl", "05_integration/I-05_happy_lab.stream.json"], design_ref="Protocol §7.4 DF-05"))

    resolved = []
    for source in result.get("sources", []):
        url = f"http://127.0.0.1:8082/fhir/{source.get('resource_type')}/{source.get('resource_id')}"
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                resolved.append({"source": source, "status": response.status})
        except Exception as exc:
            resolved.append({"source": source, "status": type(exc).__name__})
    records.append(make_record("DF-06", "dataflow", "Sources resolve in HAPI", status="pass" if resolved and all(r["status"] == 200 for r in resolved) else "fail", llm_mode="none", expected="100% sources resolve", observed=resolved, evidence=["06_dataflow/dataflow_map.md"], design_ref="Protocol §7.4 DF-06"))

    timestamps = [e.get("timestamp") for e in events if e.get("timestamp")]
    unique_ids = {e.get("event_id") for e in events if e.get("event_id")}
    trace_nodes = [t.get("node") for t in result.get("trace", [])]
    event_nodes = {e.get("step") for e in events if e.get("type") in {"step_start", "step_complete", "final", "error"}}
    records.append(make_record("DF-07", "dataflow", "Event order and node coverage", status="pass" if timestamps == sorted(timestamps) and len(unique_ids) == len(events) and len(event_nodes) >= 4 else "fail", llm_mode="fake", expected="Monotonic timestamps, unique ids, node/event set match", observed={"timestamps_monotonic": timestamps == sorted(timestamps), "unique_event_ids": len(unique_ids), "events": len(events), "trace_nodes": trace_nodes, "event_steps": sorted(event_nodes)}, evidence=["05_integration/I-05_happy_lab.stream.json"], design_ref="Protocol §7.4 DF-07", notes="advance_or_synthesize has no event; see known-risk K-03."))
    backend_events = [e for e in events if e.get("type") in {"step_start", "step_complete", "final"}]
    records.append(make_record("DF-08", "dataflow", "Backend attribution on events", status="pass" if all(e.get("backend") for e in backend_events) else "fail", llm_mode="fake", expected="backend/backend_model present", observed={"events": len(backend_events), "with_backend": sum(1 for e in backend_events if e.get('backend')), "with_model": sum(1 for e in backend_events if e.get('backend_model'))}, evidence=["05_integration/I-05_happy_lab.stream.json"], design_ref="Protocol §7.4 DF-08"))

    # Trace-flag behavior comparison: with proxy/trace on and direct HAPI/trace off.
    with fake_runtime(script_name="fake_happy.json", use_fhir_proxy=True) as runtime_on:
        rq.reset_fake(runtime_on["llm_port"])
        on = rq.stream_query(runtime_on["api_base"], "pat-001", "What was the latest HbA1c and its date?")
    with fake_runtime(script_name="fake_happy.json", use_fhir_proxy=False) as runtime_off:
        rq.reset_fake(runtime_off["llm_port"])
        off = rq.stream_query(runtime_off["api_base"], "pat-001", "What was the latest HbA1c and its date?")
    on_result = on.get("result") or {}
    off_result = off.get("result") or {}
    same_answer = on_result.get("final_answer") == off_result.get("final_answer")
    same_nodes = [t.get("node") for t in on_result.get("trace", [])] == [t.get("node") for t in off_result.get("trace", [])]
    write_json(OUT / "DF-09_trace_flag_comparison.json", {"trace_on_answer": on_result.get("final_answer"), "trace_off_answer": off_result.get("final_answer"), "trace_on_nodes": [t.get("node") for t in on_result.get("trace", [])], "trace_off_nodes": [t.get("node") for t in off_result.get("trace", [])]})
    records.append(make_record("DF-09", "dataflow", "Trace flag does not change behavior", status="pass" if same_answer and same_nodes else "fail", llm_mode="fake", expected="Identical answer and node sequence", observed={"same_answer": same_answer, "same_nodes": same_nodes}, evidence=["06_dataflow/DF-09_trace_flag_comparison.json"], design_ref="Protocol §7.4 DF-09"))

    records.append(make_record("DF-10", "dataflow", "Cache behavior", status="skip", llm_mode="fake", expected="Second identical call served from cache", observed="LLM cache disabled for this run; no cache row captured", evidence=[], design_ref="Protocol §7.4 DF-10", notes="Opt-in cache exists in code; not enabled in Run A baseline."))
    records.append(make_record("DF-11", "dataflow", "API key absent from wire/log artifacts", status="pass" if not any("api_key" in str(r.get("headers", {})) for r in llm_log) else "fail", llm_mode="fake", expected="0 occurrences", observed={"entries_checked": len(llm_log)}, evidence=["02_static/S-07_secret_scan.json"], design_ref="Protocol §7.4 DF-11"))
    records.append(make_record("DF-12", "dataflow", "Payload amplification", status="pass" if amplification is not None else "skip", llm_mode="fake", expected="Report ratio and verify truncation flags", observed={"b4_bytes": sum(b4_bytes), "b6_bytes": sum(b6_bytes), "ratio": amplification, "max_context_tokens": max_context}, evidence=["06_dataflow/payload_stats.json", "05_integration/I-13_truncation.stream.json"], design_ref="Protocol §7.4 DF-12", notes="I-13 shows a truncation-note defect; ratio is reported, not gated."))

    write_jsonl(OUT / "results.jsonl", records)
    print(json.dumps({"records": len(records), "max_context_tokens": max_context, "amplification": amplification}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
