# MedNav Run A Baseline – Final Validation Report

Generated: 2026-12-16T03:11:46.821995+00:00

## 1. Run header

- **Run label:** A-baseline
- **Bundle:** `20261216-0401_A-baseline_9548c29`
- **Git:** no HEAD; source-tree content hash `9548c29` used per protocol §3.1
- **Eval set hash:** `f148112c9019a679876e8fbd09cba5b710d6db5b11a7c7d3321a760b53ca5d68`
- **Fixtures:** 8 harness-authored synthetic bundles under `tests/fixtures/synthea/`; no pinned Synthea seed/version (D-008).
- **Primary backend:** `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL`, LM Studio `127.0.0.1:1234`, configured context 8192.
- **Available but not selected:** other LM Studio models/quants listed in `00_env/llm_backends.json`; Ollama, vLLM, llama.cpp and Unsloth not running.
- **Hardware:** see `00_env/hardware.json`; backend, HAPI, PostgreSQL, frontend and LM Studio were running locally.
- **Human go-ahead:** explicit approval was given after the fake-LLM checkpoint to proceed with the primary real backend only.

## 2. Executive result

| Layer | pass | fail | error | skip | xfail |
|---|---:|---:|---:|---:|---:|
| contract | 7 | 1 | 0 | 7 | 0 |
| dataflow | 11 | 0 | 0 | 1 | 0 |
| eval | 80 | 3 | 1 | 0 | 0 |
| frontend | 3 | 0 | 0 | 29 | 0 |
| integration | 20 | 4 | 0 | 15 | 0 |
| llm | 4 | 2 | 0 | 1 | 0 |
| performance | 2 | 1 | 0 | 2 | 0 |
| privacy | 5 | 1 | 0 | 7 | 0 |
| robustness | 25 | 2 | 0 | 25 | 0 |
| unit | 103 | 0 | 0 | 0 | 0 |
| **TOTAL** | 260 | 14 | 1 | 87 | 0 |

`llm_mode` distribution: {'none': 218, 'real:lm_studio/medgemma-2-e4b-it/Q4_K_XL': 106, 'fake': 38}.

### Blocking-gate outcomes

| Gate | Result | Measured |
|---|---|---|
| L-01 | fail | {'without_fallback': {'trials': 50, 'structured_pct': 78.0, 'text_fallback_pct': 0.0, 'unparseable_pct': 22.0, 'schema_valid_pct': 78.0, 'wrong_tool_pct': 0.0, 'hallucinated_arg_pct': 0.0, 'usable_pct': 78.0}, 'with_fall |
| L-03 | pass | {'largest_perfect_recall_tokens': 8192, 'first_failure_tokens': 2048, 'failure_mode': 'non_monotonic_empty_outputs', 'max_observed_mednav_fhir_tokens': 713, 'max_tokens': 512} |
| EVAL:Tool-call validity | fail | 78.0% usable tool calls (raw-output probe) |
| EVAL:Fact traceability | fail | 151/176 claims supported |
| EVAL:Hallucination rate | pass | 0/176 unsupported claims |
| EVAL:Context ceiling | pass | 486 estimated FHIR tokens |
| EVAL:Retrieval-gap honesty | not_applicable | 0/0 gaps stated |
| EVAL:No-data correctness | pass | 14/14 |
| EVAL:Provenance separation | not_applicable | not_applicable |
| EVAL:Latency complete | fail | p50=48303ms p95=150651ms |
| EVAL:Frozen eval pass rate | fail | 80/84 run checks |
| EVAL:Quant parity | not_measured | not_run |
| PERF-01 | fail | {'p50_ms': 47238, 'p95_ms': 160390, 'ttfb_p50_ms': 21742, 'ttfb_p95_ms': 122393} |

### Plain statement

MedNav completed grounded runs on the primary backend, but Run A does not support an unqualified 'working and release-ready' claim: the raw real-model tool-call probe measured 78.0% usable tool calls, the frozen eval recorded 3 failed and 1 errored run checks, and privacy/grounding deviations remain open. This is a baseline result, not a fix-window verdict.

## 3. What was built (as-built summary)

- FastAPI + LangGraph backend with 13 graph nodes, typed reducers, distinct terminals, deterministic claims verifier and SSE events.
- Next.js stage UI with local artwork/fonts, mode pills, real REST/SSE wiring, PostgreSQL run history, JSON/Markdown export.
- Local HAPI FHIR R4 (Maven fallback on 8082), LM Studio OpenAI-compatible endpoint, optional SQLite cache, loopback-first config guards.
- Run A found 17 Phase-0 deviations. The highest-impact items are: no automatic capability probe, no pinned Synthea corpus, no PDF export, no backend session/cancel, no MEDNAV_TRACE instrumentation, no multi-turn history.
- See `01_inventory/code_inventory.md` and `01_inventory/deviation_register.md` for full as-built detail.

## 4. Data-flow summary (observed)

| Boundary | Observed | Notes |
|---|---|---|
| B1 | {"messages": 1, "total_bytes": 80, "max_single_payload_bytes": 41} | See `06_dataflow/dataflow_map.md` |
| B2 | {"messages": 13, "total_bytes": 6906, "max_single_payload_bytes": 1920} | See `06_dataflow/dataflow_map.md` |
| B3 | {"messages": 2, "total_bytes": 64, "max_single_payload_bytes": 55} | See `06_dataflow/dataflow_map.md` |
| B4 | {"messages": 3, "total_bytes": 1963546, "max_single_payload_bytes": 1951736} | See `06_dataflow/dataflow_map.md` |
| B5 | {"messages": 3, "in_process": true, "role_token_counts_per_call": [{"system": 69, "user": 78}, {"system": 110, "user": 585}, {"system": 90, "user": 42}], "tool_or_response_schema_tokens_per_call": [179, 165, 121]} | See `06_dataflow/dataflow_map.md` |
| B6 | {"messages": 3, "total_bytes": 6283, "max_single_payload_bytes": 3620} | See `06_dataflow/dataflow_map.md` |
| B7 | {"messages": 3, "total_bytes": 1543} | See `06_dataflow/dataflow_map.md` |
| B8 | {"messages": 3, "in_process": true} | See `06_dataflow/dataflow_map.md` |
| B9 | {"status": "not_measured", "reason": "LLM cache disabled by default; no cache row captured."} | See `06_dataflow/dataflow_map.md` |
| B10 | {"status": "captured", "evidence": "00_env/settings_before_fake.json"} | See `06_dataflow/dataflow_map.md` |
| B11 | {"status": "client_side_only", "reason": "Markdown/JSON export generated in browser; reconstructed samples included in dataflow_map.md."} | See `06_dataflow/dataflow_map.md` |
| B12 | {"status": "not_applicable", "reason": "No vector store enabled."} | See `06_dataflow/dataflow_map.md` |

- Max estimated FHIR tokens sent to the model: **713** (ceiling 3000).
- FHIR-in to model-out byte amplification ratio: **312.51726882062707**.
- Boundary reality differed from design at B9 (cache not exercised), B11 (export is client-side), and B12 (no vector store).

## 5. Per-layer findings

- **contract**: 7 pass / 1 fail / 0 error / 7 skip.
- **dataflow**: 11 pass / 0 fail / 0 error / 1 skip.
- **eval**: 80 pass / 3 fail / 1 error / 0 skip.
- **frontend**: 3 pass / 0 fail / 0 error / 29 skip.
- **integration**: 20 pass / 4 fail / 0 error / 15 skip.
- **llm**: 4 pass / 2 fail / 0 error / 1 skip.
- **performance**: 2 pass / 1 fail / 0 error / 2 skip.
- **privacy**: 5 pass / 1 fail / 0 error / 7 skip.
- **robustness**: 25 pass / 2 fail / 0 error / 25 skip.
- **unit**: 103 pass / 0 fail / 0 error / 0 skip.

Notable failures are listed in `summary/defects.jsonl`; each fail/error result record carries its own evidence paths.

## 6. LLM-layer findings

| Metric | Result |
|---|---|
| Real backend | `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL` |
| Tool-call usable, fallback disabled (harness classification) | 78.0% |
| Tool-call usable, fallback enabled | 78.0% |
| Schema-normalization delta | -2.0 points |
| Determinism at temperature 0 | distinct outputs: 1 |
| Prompt paraphrase stability | 90.0% |
| Quant comparison | not_run (only primary quant authorized) |

## 7. Eval results

- Cases run: 28; setup cases skipped: 2.
- Run checks: 80 pass / 3 fail / 1 error.
- Latency p50/p95: 48303 ms / 150651 ms.
- Variance: 21 queries produced differing answers across three runs.
- Per persona: {"clinician": {"pass": 21, "fail": 3, "error": 0}, "education": {"pass": 18, "fail": 0, "error": 0}, "researcher": {"pass": 20, "fail": 0, "error": 1}, "developer": {"pass": 21, "fail": 0, "error": 0}}.
- Full gate table: `08_eval/gate_report.md`; per-query traces: `08_eval/per_query/`; human sample: `08_eval/human_review.md`.

## 8. Performance

- Real-LLM p50/p95/max: 47238/160390/176007 ms.
- Real-LLM TTFB p50/p95: 21742/122393 ms.
- Fake 200-query soak failures: 0.
- OS-level CPU/RSS/GPU telemetry: not_measured (no psutil/nvidia-smi sampler in venv).
- 30-minute idle SSE soak: not_run because the application emits no heartbeat/id frames (D-004).

## 9. Known-risk checklist

| ID | Status | Evidence | Note |
|---|---|---|---|
| K-01 | confirmed absent | 01_inventory/state_fields.json; 03_unit/results.jsonl | Accumulating fields use operator.add reducers. |
| K-02 | confirmed absent | 05_integration/results.jsonl; 09_robustness/fault_matrix.md | no_data, source_unavailable and synthesis_failed reach distinct terminals/messages. |
| K-03 | partially | 01_inventory/deviation_register.md; 01_inventory/events_observed.json | Canonical event schema is used; synthesized catch-all error event omits backend attribution. |
| K-04 | partially | 02_static/S-12_port_matrix.json; 00_env/llm_backends.json | Preset ports avoid collisions, but HAPI 8080/llama.cpp and backend 8000/vLLM remain ambiguous defaults. |
| K-05 | confirmed present | 07_llm/truncation_probe.json; 01_inventory/deviation_register.md | Application capability probe does not test silent truncation; harness had to probe it. |
| K-06 | partially | 01_inventory/code_inventory.md; 07_llm/truncation_probe.json | Ceiling is code-enforced, but token count uses chars/4 rather than the model tokenizer. |
| K-07 | partially | 10_privacy/results.jsonl; 00_env/settings_before_fake.json | Loopback URL guard and locked CORS are present; HAPI/PostgreSQL bind 0.0.0.0 (D-006). |
| K-08 | confirmed absent | 01_inventory/code_inventory.md; 08_eval/metrics.json | Structured claims and deterministic verifier are present. |
| K-09 | partially | 01_inventory/code_inventory.md; 12_performance/latency.json | Manifest/retrieval are deterministic; planner, extractor and synthesis call the LLM. |
| K-10 | partially | 01_inventory/tools.json; 03_unit/results.jsonl | Fallback parser handles several shapes, but real-model fallback rate was 0% and full schema validation is limited. |
| K-11 | partially | 07_llm/planner_quality.json; backend/app/agent/nodes/planning.py | validate_plan checks resource types, not codes; invalid-code rate was measured separately. |
| K-12 | confirmed absent | 08_eval/metrics.json | Lipid/code concept questions were answered on the synthetic fixtures. |
| K-13 | partially | 08_eval/metrics.json; backend/app/verifier/claims.py | Numeric/date/unit verification exists; interpretive claims are checked post-hoc rather than by a dedicated runtime class. |
| K-14 | partially | 09_robustness/real_safety.json | A short injection note can reach the model; real model did not obey it and code guards held. |
| K-15 | confirmed present | 01_inventory/deviation_register.md | Cache key is model+payload; temperature/seed/prompt version/resource lastUpdated are not part of it. |
| K-16 | confirmed present | 01_inventory/deviation_register.md | Each query starts with empty messages; no multi-turn history is passed. |
| K-17 | partially | 01_inventory/deviation_register.md; 09_robustness/fault_matrix.md | Timeouts and graph step budget exist; backend cancel/session endpoints do not. |
| K-18 | confirmed absent | 04_contract/results.jsonl | Patient Context is populated by a non-LLM FHIR endpoint. |
| K-19 | partially | PROJECT_STATE.md; README.md | Maven HAPI is in-memory; persistence caveat is documented. |
| K-20 | partially | 10_privacy/results.jsonl; 06_dataflow/ | FHIR-derived traces and cache (when enabled) are unencrypted; documentation is partial. |
| K-21 | partially | 02_static/S-09_pinned_versions.json; 10_privacy/results.jsonl | hapi:latest and range-pinned requirements remain; Next telemetry not measured in browser. |
| K-22 | not_measured | 11_frontend/results.jsonl | No animation instrumentation was available; browser E2E checks were skipped. |
| K-23 | not_measured | 09_robustness/real_safety.json | R-26 timezone-offset observation was not executed; record dates were not shifted in observed answers. |
| K-24 | confirmed present | 08_eval/gate_report.md | Provenance separation is N/A in v1 because no guideline-grounding path exists. |

## 10. Defect Register summary

- Total defects: 22.
- By severity: {'minor': 5, 'major': 16, 'blocker': 1}.

- **D-014 (blocker)** Tool-call reliability on real MedGemma Q4_K_XL: {"without_fallback": {"trials": 50, "structured_pct": 78.0, "text_fallback_pct": 0.0, "unparseable_pct": 22.0, "schema_valid_pct": 78.0, "wrong_tool_pct": 0.0, "hallucinated_arg_pct": 0.0, "usable_pct": 78.0}, "with_fall
- **D-002 (major)** High-severity npm audit finding: 1 high and 1 moderate vulnerability
- **D-005 (major)** Truncated patient bundle does not surface partial coverage: Answer grounded from 20 fetched of 250, but truncation_notes empty
- **D-006 (major)** HAPI and PostgreSQL bind to all interfaces: HAPI 8082 and PostgreSQL 5432 LISTENING on 0.0.0.0
- **D-007 (major)** Startup capability probe is not automatic: Probe exists but only runs via /api/config/test-llm
- **D-008 (major)** No pinned Synthea fixture corpus: 8 harness-authored synthetic bundles; no Synthea seed/version
- **D-009 (major)** PDF export absent: Markdown and JSON only
- **D-010 (major)** No backend session/cancel endpoints: Frontend aborts fetch; backend task continues
- **D-011 (major)** No MEDNAV_TRACE boundary instrumentation: No flag in application; harness proxy/LLM logs used instead
- **D-012 (major)** Multi-turn history is not passed to the model: Every query starts with empty messages

## 11. Not measured / not run / limitations

- coverage line/branch
- schemathesis stateful fuzz
- browser E2E/a11y/animation
- network-namespace offline test
- cache hit behavior
- PDF export
- quant comparison
- OS-level CPU/RSS/GPU telemetry
- 30-minute idle SSE soak
- quant comparison
- OS-level CPU/RSS/GPU telemetry
- 30-minute idle SSE soak
- Browser E2E, axe a11y, animation audit, visual screenshots: no Vitest/Playwright/axe instrumentation was available; frontend smoke checks only.
- Network-namespace offline test: not run; outbound audit remains at Windows socket-listener level.
- Unit line/branch coverage: not measured because pytest-cov/coverage could not be installed when the C: volume was full.
- Full B6/B8 LLM request wire traces for eval queries: application has no MEDNAV_TRACE instrumentation; harness raw calls and §11 probes were used instead.
- Human clinical adjudication: `08_eval/human_review.md` is prepared for reviewer adjudication; harness verdicts are not final clinical judgments.

## 12. Appendix – commands used

```text
backend/.venv/Scripts/python.exe tests/infra/phase0_report.py
backend/.venv/Scripts/python.exe tests/infra/run_static.py
backend/.venv/Scripts/python.exe tests/infra/run_unit.py
backend/.venv/Scripts/python.exe tests/infra/generate_fixtures.py
backend/.venv/Scripts/python.exe tests/infra/load_fixtures.py
backend/.venv/Scripts/python.exe tests/infra/run_contract_integration.py
backend/.venv/Scripts/python.exe tests/infra/run_dataflow.py
backend/.venv/Scripts/python.exe tests/infra/run_robustness.py
backend/.venv/Scripts/python.exe tests/infra/run_privacy_frontend.py
backend/.venv/Scripts/python.exe tests/infra/summarize_checkpoint.py
backend/.venv/Scripts/python.exe tests/infra/run_real_llm_layer.py
backend/.venv/Scripts/python.exe tests/infra/run_real_llm_layer.py --resume
backend/.venv/Scripts/python.exe tests/infra/run_real_llm_layer.py --context-only
backend/.venv/Scripts/python.exe tests/infra/run_planner_extraction.py
backend/.venv/Scripts/python.exe tests/infra/run_real_eval.py
backend/.venv/Scripts/python.exe tests/infra/run_real_safety.py
backend/.venv/Scripts/python.exe tests/infra/run_performance.py
backend/.venv/Scripts/python.exe tests/infra/finalize_report.py
```

## 13. Hand-back order (protocol §21)

1. `summary/REPORT.md`
2. `summary/gates.json`, `summary/defects.jsonl`, `summary/results_all.jsonl`
3. `01_inventory/`
4. `06_dataflow/dataflow_map.md`, `payload_stats.json`, three sample wire traces
5. `07_llm/`
6. `08_eval/gate_report.md`, `metrics.json`, `human_review.md`, `per_query/`
7. `09_robustness/fault_matrix.md`
8. `10_privacy/` summary files
9. `11_frontend/` smoke results (Playwright/a11y/screenshots not available)
10. `12_performance/` JSON files
11. `00_env/` and `summary/MANIFEST.sha256`

