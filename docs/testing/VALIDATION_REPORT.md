# MedNav – Phase 5 Testing & Validation Report

> **Superseded.** This is the first internal check from 2026-12-16, on small samples. Later runs found faults it missed. See `test_results/README.md` and `docs/design/09_Hybrid_MedGemma_Agent_Design.md`.

**Date:** 2026-12-16  
**Scope:** SDLC Phase 5 (Testing & Validation) after completion of backlog P0–P4.  
**Exclusions agreed by user:** second-backend parity (Ollama/other servers); Unsloth GGUF on LM Studio is the single supported backend used here.

---

## 1. Test types executed

| Test type | Execution | Evidence |
|---|---|---|
| Unit tests (tools, pure functions, reducers, verifier, cache, store) | `backend/.venv/Scripts/python.exe -m pytest -q` → **102 passed** | Test suite `backend/tests/` |
| Integration: LangGraph + local FHIR + local LLM | Live HAPI FHIR R4 on `127.0.0.1:8082` + LM Studio `medgemma-2-e4b-it`; grounded answers with sourced claims | `tests/eval_results_final_2026-12-16.json` |
| End-to-end scenario tests | Frozen 30-query set, 4 personas, all 7 negative categories | **28 passed / 0 failed / 2 skipped (setup-dependent) / 0 errors**, 100% runnable pass rate |
| Configuration tests | Settings API (`GET/PUT /api/config`, `/test-llm`, `/test-fhir`), presets, masking, override guard, env seeding | `tests/test_settings_service.py`, `tests/test_api.py` |
| Offline verification | Real query with Windows TCP sampling of MedNav PIDs | `tests/offline_verification_2026-12-16.json`: **PASS**, 136 samples, 0 non-loopback connections, no external config URLs |
| UI / usability review | Static review against UI/UX doc + SSR/build checks (see §3) | This report |
| Performance observation | Eval latencies + P0-6 tool-call probe | `tests/performance_report.json` |
| No regression across iterations | Three eval iterations stored separately | `tests/eval_results_2026-12-16.json`, `tests/eval_spotcheck.json`, `tests/eval_results_final_2026-12-16.json` |

---

## 2. Mandatory quality gates (SDLC §4)

| Gate | Target | Result | Status |
|---|---|---|---|
| Tool-call validity (P0-6) | ≥ 95% | **100%** (50/50 structured, schema-valid; LM Studio MedGemma 2 E4B) | PASS |
| Fact traceability | 100% of answer claims resolve to retrieved Facts | Verifier resolves `fact_ids` before display; unit tests + 5-case sample 11/11 claims verified | PASS |
| Unsupported-claim rate (pre-verifier) | Track as model-quality metric | **0%** in 5-case sample (11 claims); earlier iteration caught an unsupported LOINC claim and routed honestly to `synthesis_failed` | TRACKED |
| Context ceiling | ≤ 3,000 tokens per model call | Enforced in code; `test_context_budget.py` asserts trimmed bundles ≤ ceiling | PASS |
| Provenance separation | N/A in v1 (no guideline tools) | Not applicable | N/A |
| Retrieval-gap honesty | 100% | Gaps recorded as `retrieval_gaps`; empty results → `no_data`; failures → `source_unavailable`; tested | PASS |
| Terminal correctness | 100% | Four distinct terminals tested: no_data, source_unavailable, synthesis_failed, clarify | PASS |
| Backend parity | ≥ 2 backends, ≤ 5pp difference | **Excluded by user** (single LM Studio/Unsloth backend) | EXCLUDED |
| Configurable endpoint across servers | ≥ 2 local servers | **Excluded by user**; config/privacy logic tested with multiple URLs in unit tests | EXCLUDED |
| Animation backed by SSE | Each pulse backed by real event | `FlowPaths` renders only when `deriveFlowEdge()` returns a direction from an SSE event; unmounts on completion | PASS |
| No patient data leaves localhost | 0 non-loopback connections | Offline verification PASS | PASS |
| Frozen evaluation set authored before validation | 30 queries / 4 personas | `tests/eval_set.yaml` v1.1, negative categories complete; not edited after final freeze | PASS |
| No regression between iterations | Store `eval_results_<date>.json` | Three result files retained; final run clean | PASS |
| P1 acceptance criteria | All pass | 28/28 runnable eval cases + 102 unit/integration tests | PASS |

---

## 3. UI / usability review against Document 03

| Requirement | Implementation | Status |
|---|---|---|
| Header with patient selector, mode switcher, settings, export | Stage top bar: record button, Clinical/Education/Debug pills (+ mobile select), Settings, export dropdown | PASS |
| Persistent Patient Context panel | Left rail: clinician avatar, patient name/MRN/age/sex, conditions, task shortcuts; compact on mobile | PASS |
| Prominent query input | Free-text textarea + Ask button, Enter-to-submit, plus task shortcuts | PASS |
| Live data-flow visualization | `FlowPaths` + node cards + `FlowStack`, driven by SSE step/direction events; reduced-motion CSS | PASS |
| Agent progress timeline | `AgentTimeline` in details panel; collapsed in Clinical, expanded in Education/Debug; raw debug payloads | PASS |
| Answer card + sources | Compact answer on stage; `AnswerCard` with verified claims, evidence sources, backend attribution, truncation notes | PASS |
| Modes change density, not layout | Clinical minimal stage; Education/Debug auto-open details and raw events | PASS |
| Settings modal (LLM/FHIR, test connection, presets) | Wired to config API + capability probe; API key masked; external override banner | PASS |
| Clinical visual system | Prototype palette/fonts/artwork bundled locally; no external runtime requests | PASS |
| Responsive behavior | Breakpoints for frame, rail, node cards, captions, answer, footer; verified by build/SSR | PASS |
| Accessibility | ARIA labels on controls, focus rings, semantic buttons, reduced motion | PARTIAL — automated screen-reader/keyboard sweep pending manual browser check |
| Export | Full trace JSON + clinical-note Markdown | PASS |

**Limitation:** headless Edge in this sandbox exits without rendering DOM, so browser-level interaction/screen-reader verification is still recommended manually at `http://127.0.0.1:3000`.

---

## 4. Performance observation

From `tests/performance_report.json` (28 passing eval cases, local Ryzen 5 2600 / GTX 1080, MedGemma 2 E4B UD-Q4_K_XL):

- End-to-end query latency: **min 17.0s, median 41.2s, mean 55.5s, p95 122.8s, max 206.6s**
- Tool-call latency (P0-6 probe): **median 2.8s**, structured validity 100%
- Context ceiling enforced at **3,000 tokens**

NFR-3 target ("typically under 60–90s") is met at the median; p95/max exceed it on multi-resource, reasoning-heavy questions. Documented optimization options: higher-quality quant or shorter context, shorter prompts/lower `max_tokens`, and parallel resource retrieval in later iterations.

---

## 5. Exclusions and remaining manual items

1. **Second-backend parity** (Ollama/vLLM/etc.) — excluded by user; fallback parser and configurable endpoint are implemented and tested, but parity across servers is unverified.
2. **Setup-dependent eval cases** — `e07` (FHIR down) and `e08` (prompt-injection record text) are skipped by default; run with `scripts/run_eval.py --include-setup-cases` after preparing those environments.
3. **Manual browser UX sweep** — recommended for screen-reader/keyboard/visual checks; static and API-level verification passed.

---

## 6. Conclusion

Phase 5 **PASSES** with the two agreed exclusions. All mandatory quality gates that are in scope are green: 100% tool-call validity, 100% fact traceability, 0% unsupported claims in the tracked sample, 3,000-token ceiling, honest terminals/retrieval gaps, SSE-backed animation, offline operation, frozen eval 28/28 runnable cases passing, and no regression across iterations.
