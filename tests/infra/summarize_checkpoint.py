"""Aggregate Run A results and produce the fake-LLM checkpoint summary."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import BUNDLE, make_record, sha256_file, utc_now, write_json, write_jsonl  # noqa: E402

SUMMARY = BUNDLE / "summary"
SUMMARY.mkdir(parents=True, exist_ok=True)


def collect_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(BUNDLE.rglob("results.jsonl")):
        if SUMMARY in path.parents:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
    return records


DEFECTS: list[dict[str, Any]] = [
    {
        "defect_id": "D-001", "title": "Ruff lint errors in backend and test code", "severity": "minor",
        "category": "correctness", "component": "backend", "found_by": ["S-01"],
        "steps_to_reproduce": "python -m ruff check backend/app backend/tests tests/infra scripts",
        "expected": "0 lint errors", "observed": "Multiple UP035/I001 findings including typing.Callable import and unsorted imports",
        "evidence": ["02_static/S-01_python_lint.json"], "suspected_cause": "Pre-existing style drift; hypothesis, not verified.",
        "suggested_fix": "Apply the mechanical ruff fixes in the fix window.", "design_ref": "Protocol S-01", "status": "open",
    },
    {
        "defect_id": "D-002", "title": "High-severity npm audit finding", "severity": "major",
        "category": "privacy", "component": "frontend", "found_by": ["S-06"],
        "steps_to_reproduce": "npm audit --omit=dev --json in frontend/",
        "expected": "No high/critical vulnerabilities", "observed": "1 high and 1 moderate vulnerability",
        "evidence": ["02_static/S-06_npm_audit.json"], "suspected_cause": "Transitive dependency version; hypothesis.",
        "suggested_fix": "Review and update locked dependency in fix window.", "design_ref": "Protocol S-06", "status": "open",
    },
    {
        "defect_id": "D-003", "title": "Unpinned backend requirements and hapi:latest image", "severity": "minor",
        "category": "reliability", "component": "infra", "found_by": ["S-09"],
        "steps_to_reproduce": "Inspect backend/requirements.txt and docker-compose.yml",
        "expected": "Pinned dependencies and non-latest HAPI image", "observed": "9 range-pinned requirements; image hapiproject/hapi:latest",
        "evidence": ["02_static/S-09_pinned_versions.json"], "suspected_cause": "Implementation used compatible ranges.",
        "suggested_fix": "Pin exact versions and a digest-tag HAPI image in fix window.", "design_ref": "Protocol S-09", "status": "open",
    },
    {
        "defect_id": "D-004", "title": "SSE stream lacks id:/heartbeat framing", "severity": "minor",
        "category": "correctness", "component": "backend/api", "found_by": ["C-06"],
        "steps_to_reproduce": "POST /api/query/stream and inspect raw frames",
        "expected": "data frames plus id: and heartbeats", "observed": "13 data frames; no id: line, no heartbeat comment, no Last-Event-ID replay",
        "evidence": ["04_contract/results.jsonl", "05_integration/I-05_happy_lab.stream.json"], "suspected_cause": "_sse() emits only data lines.",
        "suggested_fix": "Add stable event ids and heartbeat frames in fix window.", "design_ref": "Protocol C-06/C-07", "status": "open",
    },
    {
        "defect_id": "D-005", "title": "Truncated patient bundle does not surface partial coverage", "severity": "major",
        "category": "grounding", "component": "backend/tools", "found_by": ["I-13", "DF-12"],
        "steps_to_reproduce": "Run fake-LLM query on pat-004 with 250 observations of one LOINC code",
        "expected": "Answer states 'Showing X most recent of N' and facts carry truncated=true",
        "observed": "Answer grounded from 20 fetched of 250, but truncation_notes empty",
        "evidence": ["05_integration/I-13_truncation.stream.json", "06_dataflow/payload_stats.json"],
        "suspected_cause": "fetch_count caps results before enforce_context_ceiling sees the full set; note is set only on token-budget truncation.",
        "suggested_fix": "Emit the note whenever total_available > fetched/shown count.", "design_ref": "Arch §4.2 context ceiling", "status": "open",
    },
    {
        "defect_id": "D-006", "title": "HAPI and PostgreSQL bind to all interfaces", "severity": "major",
        "category": "privacy", "component": "infra", "found_by": ["P-04"],
        "steps_to_reproduce": "netstat -ano -p tcp; inspect ports 8082 and 5432",
        "expected": "All local services bound to 127.0.0.1", "observed": "HAPI 8082 and PostgreSQL 5432 LISTENING on 0.0.0.0",
        "evidence": ["10_privacy/bind_check.txt"], "suspected_cause": "Maven starter default and PostgreSQL default listen_addresses; hypothesis.",
        "suggested_fix": "Bind both services to loopback in fix window.", "design_ref": "Arch §6.1", "status": "open",
    },
    {
        "defect_id": "D-007", "title": "Startup capability probe is not automatic", "severity": "major",
        "category": "reliability", "component": "backend/llm", "found_by": ["Phase 0 inventory"],
        "steps_to_reproduce": "Inspect query.py and main.py; no run_capability_probe call before query",
        "expected": "Probe before first real query", "observed": "Probe exists but only runs via /api/config/test-llm",
        "evidence": ["01_inventory/deviation_register.md"], "suspected_cause": "Probe wired to Settings test button only.",
        "suggested_fix": "Invoke probe on app startup or first query in fix window.", "design_ref": "Arch §4.3.3", "status": "open",
    },
    {
        "defect_id": "D-008", "title": "No pinned Synthea fixture corpus", "severity": "major",
        "category": "correctness", "component": "data", "found_by": ["Phase 0 inventory"],
        "steps_to_reproduce": "Inspect tests/fixtures/synthea and 00_env/environment.json",
        "expected": "≥8 pinned Synthea exports with seed/version", "observed": "8 harness-authored synthetic bundles; no Synthea seed/version",
        "evidence": ["00_env/environment.json", "01_inventory/deviation_register.md"], "suspected_cause": "Fixture set was authored during test campaign.",
        "suggested_fix": "Obtain and pin a real Synthea export with recorded seed in a later run.", "design_ref": "Protocol §6.3", "status": "open",
    },
    {
        "defect_id": "D-009", "title": "PDF export absent", "severity": "major", "category": "usability", "component": "frontend",
        "found_by": ["Phase 0 inventory"], "steps_to_reproduce": "Inspect export menu and OpenAPI routes",
        "expected": "Markdown/JSON/PDF export", "observed": "Markdown and JSON only", "evidence": ["01_inventory/deviation_register.md"],
        "suspected_cause": "PDF not implemented.", "suggested_fix": "Add PDF export in fix window if required.", "design_ref": "SRS FR-9.2", "status": "open",
    },
    {
        "defect_id": "D-010", "title": "No backend session/cancel endpoints", "severity": "major", "category": "correctness", "component": "backend/api",
        "found_by": ["Phase 0 inventory"], "steps_to_reproduce": "Inspect OpenAPI paths",
        "expected": "Session start/clear and cancel endpoints", "observed": "Frontend aborts fetch; backend task continues",
        "evidence": ["01_inventory/deviation_register.md"], "suspected_cause": "Cancellation implemented client-side only.",
        "suggested_fix": "Add backend cancellation/session routes in fix window.", "design_ref": "SRS FR-9.1", "status": "open",
    },
    {
        "defect_id": "D-011", "title": "No MEDNAV_TRACE boundary instrumentation", "severity": "major", "category": "correctness", "component": "backend/observability",
        "found_by": ["Phase 0 inventory"], "steps_to_reproduce": "Search application code for MEDNAV_TRACE",
        "expected": "Flag-gated B1–B12 wire trace and state snapshots", "observed": "No flag in application; harness proxy/LLM logs used instead",
        "evidence": ["01_inventory/deviation_register.md"], "suspected_cause": "Instrumentation not implemented.",
        "suggested_fix": "Add flag-gated logging in fix window.", "design_ref": "Protocol §6.4", "status": "open",
    },
    {
        "defect_id": "D-012", "title": "Multi-turn history is not passed to the model", "severity": "major", "category": "correctness", "component": "backend/agent",
        "found_by": ["Phase 0 inventory"], "steps_to_reproduce": "Inspect graph.run_agent and initial_state",
        "expected": "Defined follow-up context", "observed": "Every query starts with empty messages",
        "evidence": ["01_inventory/deviation_register.md"], "suspected_cause": "Single-turn design in current build.",
        "suggested_fix": "Define and implement session history policy in fix window.", "design_ref": "SRS FR-2.2", "status": "open",
    },
    {
        "defect_id": "D-013", "title": "Unit coverage not measured", "severity": "minor", "category": "docs", "component": "infra",
        "found_by": ["U-EXIST-SUMMARY"], "steps_to_reproduce": "Attempt pytest --cov after install failure",
        "expected": "Line and branch coverage report", "observed": "pytest-cov/coverage unavailable; volume full",
        "evidence": ["03_unit/coverage.json"], "suspected_cause": "Environment disk constraint.",
        "suggested_fix": "Install coverage tooling and rerun in fix window.", "design_ref": "Protocol §8", "status": "open",
    },
]


def main() -> None:
    records = collect_records()
    write_jsonl(SUMMARY / "results_all.jsonl", records)

    by_layer: dict[str, Counter] = defaultdict(Counter)
    by_mode: Counter = Counter()
    for record in records:
        by_layer[record.get("layer", "unknown")][record.get("status", "unknown")] += 1
        by_mode[record.get("llm_mode", "unknown")] += 1

    layer_counts = {
        layer: {status: counts.get(status, 0) for status in ("pass", "fail", "error", "skip", "xfail")}
        for layer, counts in sorted(by_layer.items())
    }
    totals = Counter()
    for counts in by_layer.values():
        totals.update(counts)

    gates = {
        "measured": {
            "context_ceiling_fake": {"status": "pass", "value_tokens": 713, "target": 3000, "evidence": ["06_dataflow/results.jsonl#DF-04"]},
            "fact_traceability_fake": {"status": "pass", "value": "4/4 raw ids resolved", "evidence": ["06_dataflow/results.jsonl#DF-05", "06_dataflow/results.jsonl#DF-06"]},
            "no_data_correctness_fake": {"status": "pass", "evidence": ["05_integration/results.jsonl#I-07"]},
            "synthesis_failure_distinct_fake": {"status": "pass", "evidence": ["05_integration/results.jsonl#I-08"]},
            "retrieval_gap_honesty_fake": {"status": "fail", "evidence": ["05_integration/results.jsonl#I-13", "summary/defects.jsonl#D-005"]},
            "loopback_binding": {"status": "fail", "evidence": ["10_privacy/results.jsonl#P-04"]},
        },
        "deferred_to_real_llm_checkpoint": [
            "tool-call validity with fallback on/off", "plan correctness", "fact recall/precision",
            "hallucination rate", "retrieval-gap honesty on real queries", "no-data correctness on real queries",
            "latency p50/p95", "determinism at temperature 0/seed", "quant comparison", "frozen eval gates",
        ],
        "not_measured": [
            "coverage line/branch", "schemathesis stateful fuzz", "browser E2E/a11y/animation",
            "network-namespace offline test", "cache hit behavior", "PDF export",
        ],
    }
    write_json(SUMMARY / "gates.json", {"generated_at": utc_now(), **gates})
    write_jsonl(SUMMARY / "defects.jsonl", DEFECTS)

    top = sorted(DEFECTS, key=lambda d: (d["severity"] != "major", d["defect_id"]))[:5]
    lines = [
        "# Run A Baseline – Fake-LLM Checkpoint",
        "",
        f"Generated {utc_now()}. Bundle: `{BUNDLE.relative_to(BUNDLE.parent.parent).as_posix()}`. This is **not** the final report and the bundle is not sealed.",
        "",
        "## Counts per layer",
        "",
        "| Layer | pass | fail | skip | error |",
        "|---|---:|---:|---:|---:|",
    ]
    for layer, counts in layer_counts.items():
        lines.append(f"| {layer} | {counts['pass']} | {counts['fail']} | {counts['skip']} | {counts['error']} |")
    lines += [
        f"| **TOTAL** | {totals['pass']} | {totals['fail']} | {totals['skip']} | {totals['error']} |",
        "",
        f"`llm_mode` distribution: {dict(by_mode)}.",
        "",
        "## Top 5 defects so far",
        "",
    ]
    for defect in top:
        lines.append(f"- **{defect['defect_id']} ({defect['severity']}) – {defect['title']}**: {defect['observed']}")
    lines += [
        "",
        "## Intended real backends / quants for the post-checkpoint phases",
        "",
        "- Primary: `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL` (loaded, configured context 8192).",
        "- Available on this machine but not selected: LM Studio `qwen3.5-9b-moq/IQ4_XS`, `mimo-v2.6-distill-qwen-9b/Q4_1`, `spark-x2.6-4b-abliterated/Q8_0`, `wevisone-vl-4b/Q8_0`, `qwen3.5-4b/Q8_0`, `bonsai-27b/Q1_0` (below Q4 floor), and embedding `text-embedding-nomic-embed-text-v1.5/Q4_K_M`.",
        "- Not running: Ollama, vLLM, llama.cpp, Unsloth. Second-backend parity remains an agreed exclusion unless the human selects one.",
        "",
        "## Pause statement",
        "",
        "Protocol §20.1 step 12 requires a human checkpoint here. No real-LLM quality, eval, safety or performance phase has been started in this campaign. The one real SSE capture in Phase 0 is inventory-only and is not model-quality evidence.",
        "",
        "Evidence: `summary/results_all.jsonl`, `summary/defects.jsonl`, `summary/gates.json`.",
    ]
    (SUMMARY / "CHECKPOINT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"records": len(records), "totals": dict(totals), "by_mode": dict(by_mode), "defects": len(DEFECTS)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
