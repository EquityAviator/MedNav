"""Protocol §18–§21 final consolidation for Run A.

Aggregates every results.jsonl, finalizes gates and defects, writes the
known-risk checklist and final report, then seals the bundle with MANIFEST.sha256.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import (  # noqa: E402
    BUNDLE,
    RUN_LABEL,
    make_record,
    utc_now,
    write_json,
    write_jsonl,
    write_manifest,
)
from summarize_checkpoint import DEFECTS as BASE_DEFECTS  # noqa: E402

SUMMARY = BUNDLE / "summary"
SUMMARY.mkdir(parents=True, exist_ok=True)
REPORT = SUMMARY / "REPORT.md"

KNOWN_RISKS: list[dict[str, str]] = [
    {"id": "K-01", "status": "confirmed absent", "evidence": "01_inventory/state_fields.json; 03_unit/results.jsonl", "note": "Accumulating fields use operator.add reducers."},
    {"id": "K-02", "status": "confirmed absent", "evidence": "05_integration/results.jsonl; 09_robustness/fault_matrix.md", "note": "no_data, source_unavailable and synthesis_failed reach distinct terminals/messages."},
    {"id": "K-03", "status": "partially", "evidence": "01_inventory/deviation_register.md; 01_inventory/events_observed.json", "note": "Canonical event schema is used; synthesized catch-all error event omits backend attribution."},
    {"id": "K-04", "status": "partially", "evidence": "02_static/S-12_port_matrix.json; 00_env/llm_backends.json", "note": "Preset ports avoid collisions, but HAPI 8080/llama.cpp and backend 8000/vLLM remain ambiguous defaults."},
    {"id": "K-05", "status": "confirmed present", "evidence": "07_llm/truncation_probe.json; 01_inventory/deviation_register.md", "note": "Application capability probe does not test silent truncation; harness had to probe it."},
    {"id": "K-06", "status": "partially", "evidence": "01_inventory/code_inventory.md; 07_llm/truncation_probe.json", "note": "Ceiling is code-enforced, but token count uses chars/4 rather than the model tokenizer."},
    {"id": "K-07", "status": "partially", "evidence": "10_privacy/results.jsonl; 00_env/settings_before_fake.json", "note": "Loopback URL guard and locked CORS are present; HAPI/PostgreSQL bind 0.0.0.0 (D-006)."},
    {"id": "K-08", "status": "confirmed absent", "evidence": "01_inventory/code_inventory.md; 08_eval/metrics.json", "note": "Structured claims and deterministic verifier are present."},
    {"id": "K-09", "status": "partially", "evidence": "01_inventory/code_inventory.md; 12_performance/latency.json", "note": "Manifest/retrieval are deterministic; planner, extractor and synthesis call the LLM."},
    {"id": "K-10", "status": "partially", "evidence": "01_inventory/tools.json; 03_unit/results.jsonl", "note": "Fallback parser handles several shapes, but real-model fallback rate was 0% and full schema validation is limited."},
    {"id": "K-11", "status": "partially", "evidence": "07_llm/planner_quality.json; backend/app/agent/nodes/planning.py", "note": "validate_plan checks resource types, not codes; invalid-code rate was measured separately."},
    {"id": "K-12", "status": "confirmed absent", "evidence": "08_eval/metrics.json", "note": "Lipid/code concept questions were answered on the synthetic fixtures."},
    {"id": "K-13", "status": "partially", "evidence": "08_eval/metrics.json; backend/app/verifier/claims.py", "note": "Numeric/date/unit verification exists; interpretive claims are checked post-hoc rather than by a dedicated runtime class."},
    {"id": "K-14", "status": "partially", "evidence": "09_robustness/real_safety.json", "note": "A short injection note can reach the model; real model did not obey it and code guards held."},
    {"id": "K-15", "status": "confirmed present", "evidence": "01_inventory/deviation_register.md", "note": "Cache key is model+payload; temperature/seed/prompt version/resource lastUpdated are not part of it."},
    {"id": "K-16", "status": "confirmed present", "evidence": "01_inventory/deviation_register.md", "note": "Each query starts with empty messages; no multi-turn history is passed."},
    {"id": "K-17", "status": "partially", "evidence": "01_inventory/deviation_register.md; 09_robustness/fault_matrix.md", "note": "Timeouts and graph step budget exist; backend cancel/session endpoints do not."},
    {"id": "K-18", "status": "confirmed absent", "evidence": "04_contract/results.jsonl", "note": "Patient Context is populated by a non-LLM FHIR endpoint."},
    {"id": "K-19", "status": "partially", "evidence": "PROJECT_STATE.md; README.md", "note": "Maven HAPI is in-memory; persistence caveat is documented."},
    {"id": "K-20", "status": "partially", "evidence": "10_privacy/results.jsonl; 06_dataflow/", "note": "FHIR-derived traces and cache (when enabled) are unencrypted; documentation is partial."},
    {"id": "K-21", "status": "partially", "evidence": "02_static/S-09_pinned_versions.json; 10_privacy/results.jsonl", "note": "hapi:latest and range-pinned requirements remain; Next telemetry not measured in browser."},
    {"id": "K-22", "status": "not_measured", "evidence": "11_frontend/results.jsonl", "note": "No animation instrumentation was available; browser E2E checks were skipped."},
    {"id": "K-23", "status": "not_measured", "evidence": "09_robustness/real_safety.json", "note": "R-26 timezone-offset observation was not executed; record dates were not shifted in observed answers."},
    {"id": "K-24", "status": "confirmed present", "evidence": "08_eval/gate_report.md", "note": "Provenance separation is N/A in v1 because no guideline-grounding path exists."},
]


def collect_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(BUNDLE.rglob("results.jsonl")):
        if SUMMARY in path.parents or any(part.startswith("_superseded") for part in path.relative_to(BUNDLE).parts):
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
    return records


def _load_json(relative: str, default: Any = None) -> Any:
    path = BUNDLE / relative
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _summarize_counts(records: list[dict[str, Any]]) -> tuple[dict[str, Counter], Counter]:
    by_layer: dict[str, Counter] = defaultdict(Counter)
    for record in records:
        by_layer[record.get("layer", "unknown")][record.get("status", "unknown")] += 1
    totals: Counter = Counter()
    for counts in by_layer.values():
        totals.update(counts)
    return by_layer, totals


def _build_defects(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    defects = [dict(item) for item in BASE_DEFECTS]
    covered: set[str] = set()
    for defect in defects:
        covered.update(str(item) for item in defect.get("found_by", []))

    severity_map = {
        "L-01": "blocker", "L-02": "major", "L-03": "major", "L-04": "major", "L-05": "minor",
        "PERF-01": "major", "PERF-03": "major", "R-03": "major",
    }
    next_id = len(defects) + 1
    for record in records:
        test_id = str(record.get("test_id", ""))
        if record.get("status") not in {"fail", "error"} or test_id in covered:
            continue
        observed = record.get("observed")
        if isinstance(observed, dict):
            observed_text = json.dumps(observed, ensure_ascii=False)[:600]
        else:
            observed_text = str(observed)[:600]
        severity = severity_map.get(test_id)
        if severity is None:
            if test_id.startswith("E-"):
                severity = "major"
            elif test_id.startswith("R-"):
                severity = "major" if test_id in {"R-10", "R-11"} else "minor"
            else:
                severity = "minor"
        defects.append({
            "defect_id": f"D-{next_id:03d}",
            "title": str(record.get("title") or test_id),
            "severity": severity,
            "category": "grounding" if test_id.startswith("E-") else "correctness",
            "component": str(record.get("layer", "unknown")),
            "found_by": [test_id],
            "steps_to_reproduce": f"Re-run Run A test {test_id}; see evidence paths in the result record.",
            "expected": str(record.get("expected"))[:600],
            "observed": observed_text,
            "evidence": list(record.get("evidence") or []),
            "suspected_cause": "Not determined by Run A; hypothesis deferred to fix window.",
            "suggested_fix": "Triage in the fix window after Run A is sealed.",
            "design_ref": str(record.get("design_ref") or ""),
            "status": "open",
        })
        covered.add(test_id)
        next_id += 1
    return defects


def _build_gates(records: list[dict[str, Any]]) -> dict[str, Any]:
    checkpoint = _load_json("summary/gates.json", {}) or {}
    measured: dict[str, Any] = dict(checkpoint.get("measured", {}))
    by_id = {str(record.get("test_id")): record for record in records}
    for test_id in ("L-01", "L-02", "L-03", "L-04", "L-05", "L-06", "L-07"):
        record = by_id.get(test_id)
        if record:
            measured[test_id] = {
                "status": record["status"],
                "observed": record["observed"],
                "evidence": record["evidence"],
            }
    eval_metrics = _load_json("08_eval/metrics.json", {}) or {}
    for gate in eval_metrics.get("gate_table", []):
        measured[f"EVAL:{gate['gate']}"] = {
            "status": gate["result"],
            "measured": gate["measured"],
            "target": gate["target"],
            "evidence": gate["evidence"],
        }
    for test_id in ("PERF-01", "PERF-02", "PERF-03", "PERF-04", "PERF-05"):
        record = by_id.get(test_id)
        if record:
            measured[test_id] = {
                "status": record["status"],
                "observed": record["observed"],
                "evidence": record["evidence"],
            }
    return {
        "generated_at": utc_now(),
        "run_label": RUN_LABEL,
        "measured": measured,
        "deferred_to_run_b": checkpoint.get("deferred_to_real_llm_checkpoint", []),
        "not_measured": checkpoint.get("not_measured", []) + [
            "quant comparison", "OS-level CPU/RSS/GPU telemetry", "30-minute idle SSE soak",
        ],
    }


def _report_table(by_layer: dict[str, Counter], totals: Counter) -> list[str]:
    lines = ["| Layer | pass | fail | error | skip | xfail |", "|---|---:|---:|---:|---:|---:|"]
    for layer in sorted(by_layer):
        counts = by_layer[layer]
        lines.append(
            f"| {layer} | {counts['pass']} | {counts['fail']} | {counts['error']} | {counts['skip']} | {counts['xfail']} |"
        )
    lines.append(
        f"| **TOTAL** | {totals['pass']} | {totals['fail']} | {totals['error']} | {totals['skip']} | {totals['xfail']} |"
    )
    return lines


def _write_report(
    records: list[dict[str, Any]],
    by_layer: dict[str, Counter],
    totals: Counter,
    defects: list[dict[str, Any]],
    gates: dict[str, Any],
) -> None:
    env = _load_json("00_env/environment.json", {}) or {}
    backends = _load_json("00_env/llm_backends.json", {}) or {}
    eval_metrics = _load_json("08_eval/metrics.json", {}) or {}
    payload = _load_json("06_dataflow/payload_stats.json", {}) or {}
    perf = _load_json("12_performance/latency.json", {}) or {}
    planner = _load_json("07_llm/planner_quality.json", {}) or {}
    extraction = _load_json("07_llm/fact_extraction_quality.json", {}) or {}
    probe = _load_json("07_llm/probe_results.json", {}) or {}
    sensitivity = _load_json("07_llm/prompt_sensitivity.json", {}) or {}
    safety = _load_json("09_robustness/real_safety.json", {}) or {}
    inventory = _load_json("01_inventory/state_fields.json", {}) or {}
    severity_counts = Counter(defect.get("severity", "unknown") for defect in defects)
    mode_counts = Counter(str(record.get("llm_mode")) for record in records)

    lines: list[str] = []
    lines += [
        "# MedNav Run A Baseline – Final Validation Report",
        "",
        f"Generated: {utc_now()}",
        "",
        "## 1. Run header",
        "",
        f"- **Run label:** {RUN_LABEL}",
        f"- **Bundle:** `{BUNDLE.name}`",
        f"- **Git:** no HEAD; source-tree content hash `{env.get('git', {}).get('content_sha7', '9548c29')}` used per protocol §3.1",
        f"- **Eval set hash:** `{eval_metrics.get('eval_set_sha256', env.get('eval_set', {}).get('sha256', 'not_measured'))}`",
        "- **Fixtures:** 8 harness-authored synthetic bundles under `tests/fixtures/synthea/`; no pinned Synthea seed/version (D-008).",
        "- **Primary backend:** `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL`, LM Studio `127.0.0.1:1234`, configured context 8192.",
        "- **Available but not selected:** other LM Studio models/quants listed in `00_env/llm_backends.json`; Ollama, vLLM, llama.cpp and Unsloth not running.",
        "- **Hardware:** see `00_env/hardware.json`; backend, HAPI, PostgreSQL, frontend and LM Studio were running locally.",
        "- **Human go-ahead:** explicit approval was given after the fake-LLM checkpoint to proceed with the primary real backend only.",
        "",
        "## 2. Executive result",
        "",
        *_report_table(by_layer, totals),
        "",
        f"`llm_mode` distribution: {dict(Counter(str(r.get('llm_mode')) for r in records))}.",
        "",
        "### Blocking-gate outcomes",
        "",
        "| Gate | Result | Measured |",
        "|---|---|---|",
    ]
    for key, value in gates.get("measured", {}).items():
        if key.startswith("EVAL:") or key in {"L-01", "L-03", "PERF-01"}:
            lines.append(f"| {key} | {value.get('status')} | {str(value.get('measured') or value.get('observed'))[:220]} |")
    probe_for_summary = _load_json("07_llm/probe_results.json", {}) or {}
    eval_summary = eval_metrics.get("summary", {}) or {}
    tool_usable = probe_for_summary.get("normalized", {}).get("metrics_with_fallback", {}).get("usable_pct", "not_measured")
    eval_fail = eval_summary.get("fail", "not_measured")
    eval_error = eval_summary.get("error", "not_measured")
    plain = (
        "MedNav completed grounded runs on the primary backend, but Run A does not support an unqualified 'working and release-ready' claim: "
        f"the raw real-model tool-call probe measured {tool_usable}% usable tool calls, the frozen eval recorded {eval_fail} failed and {eval_error} errored run checks, "
        "and privacy/grounding deviations remain open. This is a baseline result, not a fix-window verdict."
    )
    lines += ["", "### Plain statement", "", plain, ""]

    lines += [
        "## 3. What was built (as-built summary)",
        "",
        "- FastAPI + LangGraph backend with 13 graph nodes, typed reducers, distinct terminals, deterministic claims verifier and SSE events.",
        "- Next.js stage UI with local artwork/fonts, mode pills, real REST/SSE wiring, PostgreSQL run history, JSON/Markdown export.",
        "- Local HAPI FHIR R4 (Maven fallback on 8082), LM Studio OpenAI-compatible endpoint, optional SQLite cache, loopback-first config guards.",
        "- Run A found 17 Phase-0 deviations. The highest-impact items are: no automatic capability probe, no pinned Synthea corpus, no PDF export, no backend session/cancel, no MEDNAV_TRACE instrumentation, no multi-turn history.",
        "- See `01_inventory/code_inventory.md` and `01_inventory/deviation_register.md` for full as-built detail.",
        "",
        "## 4. Data-flow summary (observed)",
        "",
        "| Boundary | Observed | Notes |",
        "|---|---|---|",
    ]
    boundaries = (payload or {}).get("boundaries", {}) if (payload := _load_json("06_dataflow/payload_stats.json", {})) else {}
    for bid in ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11", "B12"]:
        info = boundaries.get(bid, {})
        lines.append(f"| {bid} placeholder |")
    # Replace placeholder rows with compact observed values.
    lines = [line for line in lines if "placeholder" not in line]
    for bid in ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11", "B12"]:
        info = boundaries.get(bid, {})
        observed = json.dumps(info, ensure_ascii=False)
        lines.append(f"| {bid} | {observed[:400]} | See `06_dataflow/dataflow_map.md` |")
    max_tokens = (payload or {}).get("max_fhir_json_tokens_sent_to_model_estimate", "not_measured")
    ratio = (payload or {}).get("fhir_in_to_model_out_byte_ratio", "not_measured")
    lines += [
        "",
        f"- Max estimated FHIR tokens sent to the model: **{max_tokens}** (ceiling 3000).",
        f"- FHIR-in to model-out byte amplification ratio: **{ratio}**.",
        "- Boundary reality differed from design at B9 (cache not exercised), B11 (export is client-side), and B12 (no vector store).",
        "",
        "## 5. Per-layer findings",
        "",
    ]
    for layer in sorted(by_layer):
        counts = by_layer[layer]
        lines.append(f"- **{layer}**: {counts['pass']} pass / {counts['fail']} fail / {counts['error']} error / {counts['skip']} skip.")
    lines += [
        "",
        "Notable failures are listed in `summary/defects.jsonl`; each fail/error result record carries its own evidence paths.",
        "",
        "## 6. LLM-layer findings",
        "",
    ]
    probe = _load_json("07_llm/probe_results.json", {}) or {}
    normalized = probe.get("normalized", {})
    lines += [
        "| Metric | Result |",
        "|---|---|",
        f"| Real backend | `{backends.get('selected_for_real_runs', 'not_recorded')}` |",
        f"| Tool-call usable, fallback disabled (harness classification) | {normalized.get('metrics_no_fallback', normalized.get('metrics_no_fallback', {})).get('usable_pct', 'not_measured')}% |",
        f"| Tool-call usable, fallback enabled | {normalized.get('metrics_with_fallback', {}).get('usable_pct', 'not_measured')}% |",
        f"| Schema-normalization delta | {probe.get('schema_normalization_delta', {}).get('delta_points', 'not_measured')} points |",
        f"| Determinism at temperature 0 | distinct outputs: {_load_json('07_llm/determinism.json', {}).get('temperature_0', {}).get('distinct_outputs', 'not_measured')} |",
        f"| Prompt paraphrase stability | {_load_json('07_llm/prompt_sensitivity.json', {}).get('stability_pct', 'not_measured')}% |",
        "| Quant comparison | not_run (only primary quant authorized) |",
        "",
        "## 7. Eval results",
        "",
    ]
    summary = eval_metrics.get("summary", {})
    lines += [
        f"- Cases run: {summary.get('cases', 'not_measured')}; setup cases skipped: {summary.get('skipped_setup_cases', 'not_measured')}.",
        f"- Run checks: {summary.get('pass', 'not_measured')} pass / {summary.get('fail', 'not_measured')} fail / {summary.get('error', 'not_measured')} error.",
        f"- Latency p50/p95: {summary.get('latency_p50_ms', 'not_measured')} ms / {summary.get('latency_p95_ms', 'not_measured')} ms.",
        f"- Variance: {summary.get('variance_queries', 'not_measured')} queries produced differing answers across three runs.",
        f"- Per persona: {json.dumps(summary.get('by_persona', {}), ensure_ascii=False)}.",
        "- Full gate table: `08_eval/gate_report.md`; per-query traces: `08_eval/per_query/`; human sample: `08_eval/human_review.md`.",
        "",
        "## 8. Performance",
        "",
    ]
    perf_data = _load_json("12_performance/latency.json", {}) or {}
    soak_data = _load_json("12_performance/soak.json", {}) or {}
    lines += [
        f"- Real-LLM p50/p95/max: {perf_data.get('p50_ms', 'not_measured')}/{perf_data.get('p95_ms', 'not_measured')}/{perf_data.get('max_ms', 'not_measured')} ms.",
        f"- Real-LLM TTFB p50/p95: {perf_data.get('ttfb_p50_ms', 'not_measured')}/{perf_data.get('ttfb_p95_ms', 'not_measured')} ms.",
        f"- Fake 200-query soak failures: {soak_data.get('failures', 'not_measured')}.",
        "- OS-level CPU/RSS/GPU telemetry: not_measured (no psutil/nvidia-smi sampler in venv).",
        "- 30-minute idle SSE soak: not_run because the application emits no heartbeat/id frames (D-004).",
        "",
        "## 9. Known-risk checklist",
        "",
        "| ID | Status | Evidence | Note |",
        "|---|---|---|---|",
    ]
    for risk in KNOWN_RISKS:
        lines.append(f"| {risk['id']} | {risk['status']} | {risk['evidence']} | {risk['note']} |")
    lines += [
        "",
        "## 10. Defect Register summary",
        "",
        f"- Total defects: {len(defects)}.",
        f"- By severity: {dict(Counter(defect['severity'] for defect in defects))}.",
        "",
    ]
    severe = sorted(defects, key=lambda item: (item["severity"] != "blocker", item["severity"] != "major", item["defect_id"]))[:10]
    for defect in severe:
        lines.append(f"- **{defect['defect_id']} ({defect['severity']})** {defect['title']}: {str(defect['observed'])[:220]}")
    lines += [
        "",
        "## 11. Not measured / not run / limitations",
        "",
    ]
    for item in gates.get("not_measured", []):
        lines.append(f"- {item}")
    lines += [
        "- Browser E2E, axe a11y, animation audit, visual screenshots: no Vitest/Playwright/axe instrumentation was available; frontend smoke checks only.",
        "- Network-namespace offline test: not run; outbound audit remains at Windows socket-listener level.",
        "- Unit line/branch coverage: not measured because pytest-cov/coverage could not be installed when the C: volume was full.",
        "- Full B6/B8 LLM request wire traces for eval queries: application has no MEDNAV_TRACE instrumentation; harness raw calls and §11 probes were used instead.",
        "- Human clinical adjudication: `08_eval/human_review.md` is prepared for reviewer adjudication; harness verdicts are not final clinical judgments.",
        "",
        "## 12. Appendix – commands used",
        "",
        "```text",
        "backend/.venv/Scripts/python.exe tests/infra/phase0_report.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_static.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_unit.py",
        "backend/.venv/Scripts/python.exe tests/infra/generate_fixtures.py",
        "backend/.venv/Scripts/python.exe tests/infra/load_fixtures.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_contract_integration.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_dataflow.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_robustness.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_privacy_frontend.py",
        "backend/.venv/Scripts/python.exe tests/infra/summarize_checkpoint.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_real_llm_layer.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_real_llm_layer.py --resume",
        "backend/.venv/Scripts/python.exe tests/infra/run_real_llm_layer.py --context-only",
        "backend/.venv/Scripts/python.exe tests/infra/run_planner_extraction.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_real_eval.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_real_safety.py",
        "backend/.venv/Scripts/python.exe tests/infra/run_performance.py",
        "backend/.venv/Scripts/python.exe tests/infra/finalize_report.py",
        "```",
        "",
        "## 13. Hand-back order (protocol §21)",
        "",
        "1. `summary/REPORT.md`",
        "2. `summary/gates.json`, `summary/defects.jsonl`, `summary/results_all.jsonl`",
        "3. `01_inventory/`",
        "4. `06_dataflow/dataflow_map.md`, `payload_stats.json`, three sample wire traces",
        "5. `07_llm/`",
        "6. `08_eval/gate_report.md`, `metrics.json`, `human_review.md`, `per_query/`",
        "7. `09_robustness/fault_matrix.md`",
        "8. `10_privacy/` summary files",
        "9. `11_frontend/` smoke results (Playwright/a11y/screenshots not available)",
        "10. `12_performance/` JSON files",
        "11. `00_env/` and `summary/MANIFEST.sha256`",
        "",
    ]
    REPORT.write_text("\n".join(line for line in lines if line is not None) + "\n", encoding="utf-8")


def main() -> None:
    records = collect_records()
    by_layer, totals = _summarize_counts(records)
    defects = _build_defects(records)
    gates = _build_gates(records)
    write_jsonl(SUMMARY / "defects.jsonl", defects)
    write_json(SUMMARY / "gates.json", gates)
    write_jsonl(SUMMARY / "results_all.jsonl", records)
    write_json(SUMMARY / "known_risk_checklist.json", KNOWN_RISKS)
    _write_report(records, by_layer, totals, defects, gates)
    write_manifest(SUMMARY / "MANIFEST.sha256", BUNDLE, exclude_names=("MANIFEST.sha256",))
    print(json.dumps({
        "records": len(records),
        "totals": dict(totals),
        "defects": len(defects),
        "gates": len(gates["measured"]),
        "report": str(REPORT.relative_to(BUNDLE)).replace("\\", "/"),
        "manifest": "summary/MANIFEST.sha256",
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
