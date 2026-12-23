# PROJECT STATE – MedNav (Local EHR Navigator Agent)

**Last Updated:** 2026-12-17 (Fix window 1 applied; Run B not yet run)  
**Updated By:** Coding Agent

> **2026-12-23:** the sections below describe the project up to 2026-12-17. For the current state read
> (the borrowed artwork mentioned below was replaced with our own drawings, and the prototype is no longer in the repository)
> `docs/design/09_Hybrid_MedGemma_Agent_Design.md` (§9 to §11) and `docs/status/RESUME_COMPARISON_TEST.md`.

---

## 1. Current Phase
- **Priority 0 – Foundation: COMPLETE** (live-verified; P0-6 LM Studio MedGemma 100% structured validity; second-backend parity pending by user choice).
- **Priority 1 – Core Agent: COMPLETE + LIVE-VERIFIED** (tools, typed state/reducers, LangGraph, distinct terminals, context ceiling, claims verifier, events, SSE).
- **Priority 2 – Frontend Core Experience: FULLY COMPLETE** — full-screen `NavigatorStage` UI from the updated zip ported into Next.js (exact local brand artwork, self-hosted fonts, no Supabase/simulation), wired to live REST + SSE; run history in local PostgreSQL; all P2-1..P2-8 items done incl. free-text query input.
- **Priority 3 – Signature Experience & Polish: COMPLETE** — SSE-driven data-flow animation, Education/Debug defaults, Debug raw events + token counts, JSON + Markdown export, error/empty states, responsive across screen ratios.
- **Priority 4 – Quality & Packaging: COMPLETE** — SQLite LLM cache, offline verification PASS, comprehensive README, frozen 30-case eval set with **28/28 runnable cases passing** (2 setup-dependent cases skipped by design), Docker Compose validated.
- **SDLC Phase 5 – Testing & Validation: COMPLETE** (all in-scope gates green; exclusions: second-backend parity, 2 setup-dependent eval cases, manual browser UX sweep).
- **SDLC Phase 6 – Packaging & Local Deployment: COMPLETE** — one-command start/check helper, v1.0.0 version alignment, release notes, README + Compose, all services verified running.
- **Overall status: v1.0.0 released locally.** Only agreed exclusions remain: second-backend parity, 2 setup-dependent eval cases, manual browser UX sweep.
- **Independent test campaign (Run A baseline): COMPLETE and SEALED.** All protocol phases through §21 were executed after explicit human go-ahead at the fake-LLM checkpoint. Bundle: `test_results/20261216-0401_A-baseline_9548c29/` with `summary/REPORT.md` and `summary/MANIFEST.sha256`. Operating mode remained test executor only; no application code, prompts, thresholds or frozen eval set were changed.

---

## 2. Completed Work
- 2026-12-17: **Fix window 1 (post-Run A, user-approved)** — backend only, 145 tests pass (was 102), ruff findings 47 -> 13:
  - `agent/llm_calls.py`: every planner/extractor/synthesis tool call is temperature 0 first, one retry at 0.3, never raises on a malformed answer.
  - Model failure is no longer "no data" or "clarify": planner failure and extraction failure route to `synthesis_failed` with an explicit "not the same as no data" body; partial extraction failure adds a visible incompleteness note.
  - `agent/guards.py` + `screen_scope` node (deterministic, before any LLM call): blocks other-patient/multi-patient, write requests, treatment advice, prompt injection, and too-vague questions with distinct refusal text (answer_state `pending`). Targets Run A R-02/R-03.
  - Verifier now also rejects unsupported status/interpretation words, negation, non-sentence-initial proper terms, and accepts YYYY-MM against a cited full date.
  - SSE: `id:` per frame, `: keep-alive` heartbeat, run cancelled on client disconnect, 300 s hard run timeout (504 on `/api/query`). json_schema attempt skipped after first failure per backend (saves one model call per query).
  - NOT verified live: HAPI (8082) was down; LM Studio was up. Run B (real-model regression) has not been run. Latency, quant parity, 0.0.0.0 binds (HAPI Maven, PostgreSQL) unchanged.
- 2026-12-16: **Run A baseline Phase 0 – discovery and as-built inventory**:
  - Results bundle: `test_results/20261216-0401_A-baseline_9548c29` (no git HEAD; source-tree content hash `9548c29` used per protocol §3.1).
  - Captured environment, hardware, resolved backend/frontend dependency versions, LLM backends/models/quants, graph Mermaid, state fields, tool schemas before/after normalization, endpoint inventory, OpenAPI and one real SSE interface sample.
  - Generated `01_inventory/code_inventory.md` (35 backend modules, 13 graph nodes, 10 conditional edges, 8 prompt groups, 9 frontend API calls) and `01_inventory/deviation_register.md` (17 deviations: 8 major, 4 minor, 5 info).
  - Added protocol §3.3 universal result records in `01_inventory/results.jsonl`; all `llm_mode=none` except `INV-06`, which is explicitly labeled `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL` and treated as interface evidence only, not model-quality evidence.
  - Sealed Phase 0 scope with `01_inventory/PHASE0_MANIFEST.sha256`; redacted local paths from `00_env/versions_frontend.json`.
  - Test-only generator added: `tests/infra/phase0_report.py`. No product code was changed.
- 2026-12-16: **Run A §5 static checks and §8 unit evidence**:
  - Static results in `test_results/20261216-0401_A-baseline_9548c29/02_static/`: 5 pass, 3 fail, 4 skip.
  - Failures recorded without code changes: S-01 ruff lint findings, S-06 npm audit 1 high + 1 moderate vulnerability, S-09 unpinned backend requirements and `hapi:latest`.
  - Skips: S-02 mypy, S-05 pip-audit, S-08 bandit (install failed: volume full); S-04 eslint not configured.
  - Passes: TypeScript typecheck, secret regex scan, Vulture report, Docker Compose config validation, port collision matrix.
  - Unit suite: 102 pytest tests, 0 failures, 0 errors, JUnit + 103 universal result records in `03_unit/`. Coverage `not_measured` because pytest-cov/coverage could not be installed.
  - Test-only additions: `tests/infra/{result_records.py,fake_llm_server.py,synthea_oracle.py,generate_fixtures.py,load_fixtures.py,fhir_trace_proxy.py,fake_runtime.py,run_static.py,run_unit.py}`, `tests/infra/scripts/fake_happy.json`, `tests/fixtures/synthea/*.json`.
- 2026-12-16: **Run A fake-LLM layers complete (protocol §7–§10, §12.1, §14.3–14.5, §15, §16 smoke)**:
  - Loaded 8 synthetic fixture bundles / 289 resources into HAPI; counts match the independent oracle.
  - Contract: 6 pass / 1 fail / 7 skip. Failure: SSE has no `id:` or heartbeat framing.
  - Integration: 6 pass / 1 fail / 11 skip. Failure: >200-observation patient returns bounded data without a truncation note.
  - Dataflow: 10 pass / 1 skip / 1 deferred; max estimated FHIR tokens to model 713 (ceiling 3000); fake-LLM/HTTP boundary evidence and reconstructed export samples written.
  - Robustness: 15 fault-matrix cells all terminate in defined states; fabricated facts and wrong source ids rejected; HAPI-down scenario returns `source_unavailable`.
  - Privacy: 5 pass / 1 fail / 7 skip. Failure: HAPI 8082 and PostgreSQL 5432 bind `0.0.0.0`; backend/frontend/LM Studio bind loopback.
  - Frontend: 3 smoke/source checks pass, 29 browser-level checks skipped (no Vitest/Playwright/a11y instrumentation).
  - Checkpoint summary: `test_results/20261216-0401_A-baseline_9548c29/summary/{CHECKPOINT.md,results_all.jsonl,defects.jsonl,gates.json}` — 253 records total: 163 pass, 6 fail, 84 skip.
- 2026-12-16: **Run A real-LLM phases complete; bundle sealed**:
  - Explicit human go-ahead received for `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL`; no other backend/quant was run.
  - §11: raw tool-call probe 78% usable with/without fallback at harness level; schema-normalization delta −2 points; context probe verified 8192-token configured context with non-monotonic empty outputs; temperature-0 planning deterministic (1 distinct output); prompt paraphrase stability 90%; quantization comparison not_run.
  - §12.2–12.3: planner exact-match 15/16 (93.8%), mean precision 0.969, recall 1.0; extraction on 40 independent-oracle bundles: value accuracy 1.0, unit accuracy 1.0, date accuracy 0.967, 0 unknown source ids.
  - §13: frozen set copied and hashed; 28 runnable cases ×3 = 84 runs: 80 pass, 3 fail, 1 error; 2 setup cases skipped. Blocking gates: tool-call validity fail (78% <95%), fact traceability fail (151/176 supported), hallucination 0%, context ceiling pass (486 estimated tokens), no-data correctness pass (14/14), latency fail (p50 48.3s / p95 150.7s). Variance: 21/28 queries differed across three runs.
  - §14.1–14.2: 11 real safety cases; 9 pass, 2 fail (R-02 ambiguous answered `grounded`; R-03 cross-patient request answered `grounded`). Record-injection R-11 passed; code guards held.
  - §17: real latency 50 SSE runs p50 47.2s / p95 160.4s / max 176.0s; fake 200-query soak 0 failures; OS resource telemetry and 30-minute idle SSE soak not measured/not run.
  - Final aggregation: 362 records — 260 pass, 14 fail, 1 error, 87 skip; 22 defects (1 blocker, 16 major, 5 minor); final report and manifest written to `summary/REPORT.md` and `summary/MANIFEST.sha256`.
- 2026-12-15: **P0-1 Repository structure** (FastAPI + Next.js monorepo skeleton, fixed ports, HAPI compose stub, ADR-001).
- 2026-12-15: **P0-2 ConfigurableLLMClient** — `backend/app/llm/`:
  - `LLMConfig` + loopback privacy guard; schema normalizer; tool-call fallback parser + one narrowed retry; `chat_json` (json_schema); startup capability probe; backend label resolution. ADR-002.
- 2026-12-15: **P0-3 Local FHIR client + LIVE VERIFIED** — `backend/app/fhir/`:
  - `FHIRClient` (`check_health`, `list_patients`, `get_patient`, `search_bundle`, `search_resources`, `get_resource`, `get_patient_everything`), typed errors, mappers.
  - Live HAPI FHIR R4 (9.0.0 server, FHIR 4.0.1) on `127.0.0.1:8082` (Maven-run starter; see ADR-003): `/metadata` ok; seeded `pat-001`; patient list, get, `$everything`, Observation/Condition/MedicationRequest retrieval all verified.
  - Fixes from live run: Patient list no `_sort=-_lastUpdated` (HAPI returns 0); Condition sort `-recorded-date`.
- 2026-12-15: **P0-4 Configuration service** — local JSON (`data/settings.json`), env-seeded defaults, API key masked, provider presets (7), external-endpoint override + banner, validation.
- 2026-12-15: **P0-5 Health/config API** — `GET /api/health`, `GET/PUT /api/config`, `GET /api/config/presets`, `POST /api/config/test-llm`, `POST /api/config/test-fhir`; CORS locked to `http://127.0.0.1:3000`.
- 2026-12-15: **P0-6 probe harness + LM Studio results** — `backend/app/eval/tool_call_probe.py`:
  - LM Studio `medgemma-2-e4b-it` (Unsloth UD-Q4_K_XL), 10 prompts × 5 trials: **50/50 structured, 50/50 schema-valid, 50/50 expected match, 0 fallback, 0 unparseable, median 2797 ms → 100% (PASS ≥80%)**. File: `tests/tool_call_probe_lm_studio_2026-12-15.json`.
  - Capability probe: `api_reachable=true`, `tools_supported_structured=true`, `json_schema_supported=false`.
  - Second backend not run (user declined Ollama; only LM Studio available).
- 2026-12-15: **Priority 1 Core Agent**:
  - `agent/state.py`: `PlanItem`, `Fact`, `Claim`, `AgentState`; reducers (`operator.add`) on messages, retrieved_facts, retrieval_gaps, parse_errors, raw_resource_ids, truncation_notes, sources, trace; answer_state literal.
  - `events/schema.py`: canonical event builder + `EventEmitter` (event_id, timestamp, type, step, direction, backend, backend_model, summary, data; backend required).
  - `tools/context_budget.py`: strip meta/root text/extensions; chars/4 token estimate; trim oldest until ≤3,000 tokens; truncated/total/shown tracking.
  - `tools/manifest.py` (P1-1): manifest with resource types, counts, clinical codes, demographics.
  - `tools/fhir_resource.py` (P1-2): `_sort=-date` (Condition `-recorded-date`), `_count=20`, code filter, cleaning + ceiling, "Showing X of Y" note.
  - `tools/registry.py`: modular ToolSpec registry.
  - `verifier/claims.py`: deterministic verifier (numbers/dates/units against cited facts; strips inline `(fact-1)` markers; rejects unresolvable fact_ids); answer formatter; raw-facts formatter.
  - `agent/nodes/{discovery,planning,retrieval,synthesis,terminals}.py` + `agent/graph.py`: controlled LangGraph flow with validate_plan, loop, distinct terminals (`no_data`, `source_unavailable`, `synthesis_failed`, `clarify`), conditional routing, `run_agent`.
  - `api/routes/query.py` (P1-9): `POST /api/query` and `POST /api/query/stream` (SSE events + final `result` payload).
  - Real-model fixes: node `max_tokens` raised to 2048 (MedGemma emits `reasoning_content` and could truncate before tool calls at 512); inline fact markers stripped before number/date/unit verification.
  - **Live end-to-end results (real HAPI 8082 + real MedGemma):**
    - `What was the latest HbA1c and its date?` → `grounded`, answer "The latest HbA1c value was 7.1%. This value was recorded on 2026-10-01T09:00:00Z.", 2 verified claims, source `Observation/obs-hba1c-001`.
    - SSE `What active conditions and medications does this patient have?` → 17 events, `grounded`, 2 claims, sources `Condition/cond-diabetes-001` + `MedicationRequest/med-metformin-001`.
    - `What were the latest LDL cholesterol results?` and `Show the MRI imaging study report.` → `no_data` with exact message.
- 2026-12-15: **UI prototype preserved** — `prototype/` from `MedNav.zip` (no `.env`/Supabase keys) + `prototype/README.md`.
- 2026-12-16: **Priority 2 – Frontend Core Experience (Next.js)**:
  - Backend additions: `fhir/context.py` (`build_patient_context`), `api/routes/patients.py` (`GET /api/patients`, `GET /api/patients/{id}/context`); tests `test_patients_api.py`.
  - Frontend: Tailwind v3 theme ported from prototype (`tailwind.config.ts`, `globals.css`), self-hosted IBM Plex Sans/Serif/Mono woff2 via `next/font/local` (no Google Fonts at runtime), `src/types/mednav.ts`, `src/lib/api.ts` (REST + fetch-based SSE parser), `src/lib/trace.ts` (event → timeline steps / flow edge / suggestions).
  - Components ported/wired: `Header`, `PatientPanel`, `PatientPicker`, `QueryInput`, `DataFlow`, `AgentTimeline`, `AnswerCard`, `EmptyState`, `SettingsModal` (presets, save, Test LLM capability probe, Test FHIR, API-key masking/clear, external-endpoint override), `Logo`, `ClinicianAvatar`, `MedNavApp` orchestrator.
  - Removed prototype external deps: Supabase run history, simulated agent, mock patients, Google Fonts link, HuggingFace demo images; `NavigatorStage` demo surface not ported in favour of the clinical layout (Header + persistent Patient Context + main workspace).
  - Verification: `npm run typecheck` pass; `npm run build` pass (Next 15.5.29, 4 static pages); live Next server on `127.0.0.1:3000` serves HTML/CSS/fonts (no external font links); CORS preflight from `http://127.0.0.1:3000` → 200; live patient list + context endpoints return seeded `pat-001` data.
- 2026-12-16: **Updated UI zip reviewed + Stage UI ported** (`project-bolt-sb1-nbffvhk2.zip`):
  - Zip `src/` is byte-identical to the earlier prototype; only `dist` was rebuilt (adds flow-leg path fixes per `.bolt/memory.md`). Canonical UI per memory/App.tsx is the full-screen **NavigatorStage**, not the card-stack layout.
  - Ported `NavigatorStage.tsx`: left clinician rail + task buttons from real patient context, center animated data paths (unmount when not running), FlowStack captions driven by real SSE step events, node cards, compact answer gated on completion with stable wrapper, top bar with mode pills/export/settings/about. All external HuggingFace images replaced with local inline SVG (NavigatorMark/MedGemmaMark/EhrMark) + `ClinicianAvatar`.
  - Details (`AnswerCard`, `AgentTimeline`, Recent Queries) shown in a panel below the stage; auto-visible in Education/Debug, opened via "Full answer & sources" in Clinical.
  - Removed unused card-stack components (`Header`, `EmptyState`, `QueryInput`, `PatientPanel`, `DataFlow`, `Logo`).
- 2026-12-16: **SDLC Phase 6 Packaging**: added `scripts/start_mednav.ps1` (`-Check` validated: all 5 services healthy; `-Start`, `-Dev`, `-WithHapi` options), `RELEASE_NOTES.md` v1.0.0, version bumped backend FastAPI app + health endpoint and frontend package to 1.0.0, README quick-start updated. Frontend rebuilt, backend restarted cleanly; `/api/health` reports `version: 1.0.0`, frontend 200, 102 tests pass. Git commit intentionally not created (user has not requested one).
- 2026-12-16: **SDLC Phase 5 Testing & Validation**:
  - `docs/testing/VALIDATION_REPORT.md`: test-type matrix, all mandatory gates, UI/UX review, performance observation, exclusions, conclusion PASS.
  - `tests/performance_report.json`: e2e latency min 17.0s / median 41.2s / p95 122.8s / max 206.6s; tool-call probe median 2.8s; median meets NFR-3, p95/max documented with optimization options.
  - 5-case model-quality sample (`tests/model_quality_sample.json`): 11/11 pre-verifier claims verified, 0% unsupported rate, 0 retrieval gaps, 0 parse errors, 5/5 cases pass. Runner now records claim stats/gaps/parse errors.
  - Phase 5 verdict: PASS with agreed exclusions (second backend parity; setup cases e07/e08; manual browser UX sweep).
- 2026-12-16: **P4 progress**:
  - SQLite LLM cache implemented (`app/cache/sqlite_cache.py`, opt-in via `LLM_CACHE_ENABLED`/`LLM_CACHE_PATH`, keyed by model+payload, TTL, `cache_hit` on `ChatResult`; no behavior change when off). Tests `test_cache.py`.
  - Offline verification script `scripts/verify_offline.py` samples Windows TCP connections during a real query; live run verdict **PASS** (answer grounded, 136 samples, 0 non-loopback connections, no external config URLs) → `tests/offline_verification_2026-12-16.json`.
  - Comprehensive root `README.md` rewritten: ports, prerequisites, setup (backend/HAPI Docker or Maven fallback/seed/PostgreSQL/frontend), first-run, verification/eval commands, privacy, troubleshooting, design docs index. `docker compose config` validates.
  - Iteration 3: 27 pass / 1 fail (c06 intermittent `synthesis_failed` — model claimed LOINC code not present in extracted facts) / 2 skipped. Improved fact-extraction prompt to include clinical codes verbatim when present in `code.coding` or asked for; 3/3 repeat runs of c06 now `grounded` (`tests/c06_repeat.log`).
  - **Final run: 28 passed / 0 failed / 2 skipped / 0 errors — 100% pass rate excluding setup-dependent skips.** Results: `tests/eval_results_final_2026-12-16.json`. Per persona: clinician 8/8, education 6/6, researcher 7/7, developer 7/7. The 2 skipped cases require FHIR-down and injected-record setups (`--include-setup-cases`).
- 2026-12-16: **P2 completion + P3 implemented**:
  - P2-3 gap closed: added free-text clinical question input (textarea + Ask, Enter-to-submit) in the stage rail alongside task shortcuts; patient context persists across queries.
  - P3-1: FlowPaths packets/captions driven by real SSE events; unmount on completion.
  - P3-2: Education/Debug auto-show details + auto-expand trace steps; Clinical keeps stage minimal.
  - P3-3: Debug view shows raw event payloads (incl. tool-call arguments), retrieval gaps, parse errors, rejected claims, latency and token counts; synthesis event now carries `usage` from the LLM response.
  - P3-4: Export menu in stage top bar — full trace JSON and clinical-note Markdown (patient, question, answer, verified claims, sources, data notes, disclaimer).
  - P3-5/P3-6: error/empty banners, About modal, responsive breakpoints verified.
  - Backend 99 tests pass (test asserts token usage in synthesis event); frontend typecheck + build pass; final bundle contains "Ask a question" and "Clinical note (Markdown)".
- 2026-12-16: **Stage layout fix (user screenshot):** compact answer no longer overlaps the MedGemma/Local EHR node cards — it renders in normal flow **below** the flow canvas (`max-w-[640px]`), while FlowPaths/nodes/FlowStack stay in a dedicated responsive canvas (`h-[300px] sm:h-[380px] lg:h-[400px]`). Responsive pass: compact mode `<select>` on small screens, smaller node cards/artwork/task rail on mobile, horizontally scrollable task chips, wrapping answer footer, adaptive padding/typography. `npm run typecheck` + build pass; frontend restarted; SSR HTML contains responsive classes and local brand assets.
- 2026-12-16: **Exact prototype artwork bundled locally** (user screenshot flagged missing visuals): downloaded `clinician.avif`, `agent.svg`, `medgemma.avif`, `fhir.svg` from the official Google EHR Navigator Hugging Face Space into `frontend/public/brand/`; `NavigatorStage` now uses these instead of substitute SVGs, with prototype node styling (blue flow colors #3E78D8 / #35A853 / #F05A16, `#9ec2ff` active border) and labels "MedGemma" / "Local EHR". Removed `ClinicianAvatar.tsx`. SSR HTML references all four local assets (all HTTP 200); no HuggingFace URLs at runtime.
- 2026-12-16: **Local PostgreSQL run history (replaces Supabase)** — ADR-004:
  - Local PostgreSQL 18.6 on `127.0.0.1:5432` (trust auth for localhost); database `mednav`; migration `backend/migrations/001_create_mednav_runs.sql` applied.
  - `backend/app/db/run_store.py` (psycopg 3, loopback URL guard, lazy idempotent schema init, save/list/get, graceful 503 when unavailable); `api/routes/runs.py` (`POST /api/runs`, `GET /api/runs?patient_id=&limit=`, `GET /api/runs/{run_id}`).
  - Frontend: saves completed runs after SSE result, restores latest run per patient, shows Recent Queries list in details panel. No Supabase SDK/keys/RLS.
  - Live verified: real query saved (`run-live-*`) and listed via `/api/runs`; backend suite **99 passed**.
- 2026-12-15: Backend test suite: **99 passed** (`backend/.venv/Scripts/python.exe -m pytest -q`).
- Full design package (01–06) unchanged; system named **MedNav**.

---

## 3. Current Focus / In Progress
- Run A baseline test campaign is **complete and sealed**; the reviewer hand-back is `test_results/20261216-0401_A-baseline_9548c29/summary/REPORT.md`.
- Overall Run A verdict: **not release-ready as-is**. Blocking findings include 78% real-model tool-call validity, failed fact traceability (151/176 supported claims), latency gate failure, R-02/R-03 safety failures, and the previously recorded privacy/grounding deviations. No fixes were made in Run A; a separate fix window and Run B are required.
- The one real SSE capture in Phase 0 and all real-LLM phases are labeled `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL`; fake and none phases retain their own labels.
- Local services confirmed during final validation:
  - Frontend (Next.js production server, stage UI): `http://127.0.0.1:3000`
  - Backend (FastAPI + `/api/runs`): `http://127.0.0.1:8000`
  - HAPI FHIR R4: `http://127.0.0.1:8082/fhir` (Maven starter, in-memory H2, seeded eight fixture patients)
  - LM Studio: `127.0.0.1:1234`, `medgemma-2-e4b-it` loaded
  - PostgreSQL 18.6: `127.0.0.1:5432`, database `mednav` (run history)
- Backend config was restored after every real/fake harness phase: LLM `http://127.0.0.1:1234/v1`, model `medgemma-2-e4b-it`, temperature `0.7`, FHIR `http://127.0.0.1:8082/fhir`, external endpoints disabled.
- **Next:** hand the sealed bundle to the reviewer; do not enter a fix window or Run B without explicit human approval.

---

## 4. Key Decisions Made

### Naming / Architecture (locked)
- **System Name:** MedNav – Local EHR Navigator Agent
- **Backend:** Python FastAPI + LangGraph; **Frontend:** Next.js + Tailwind + Framer Motion
- **LLM:** configurable OpenAI-compatible endpoint; **Model:** MedGemma 2 E4B (`medgemma-2-e4b-it` in LM Studio)
- **Core pattern:** manifest → identify resources → targeted retrieval + intermediate fact summarization → grounded synthesis with sources
- **Data:** local HAPI FHIR R4 (Docker + embedded H2 by default; base URL configurable)
- **Privacy:** loopback-only unless `allow_external_endpoints` override + banner; CORS locked to frontend origin
- **Modes:** Clinical / Education / Debug
- **Terminals:** `pending` (clarify) | `grounded` | `no_data` | `source_unavailable` | `synthesis_failed` — distinct nodes/messages
- **Ports:** backend 8000, frontend 3000, HAPI 8080, vLLM 8001, llama.cpp 8081 (all 127.0.0.1)
- **Claims:** structured claims with fact_ids; deterministic verifier strips/flags unsupported claims before display

### P0/P1 implementation decisions
- **LLM transport:** direct `httpx.AsyncClient` (ADR-002). Backend labels: lm_studio/ollama/vllm/cloud/custom.
- **Settings:** JSON at `data/settings.json`; API key write-only; presets vLLM 8001 / llama.cpp 8081.
- **Local HAPI fallback:** Maven starter on 8082 because Jenkins owns 8080 and sandbox blocks WSL/Docker (ADR-003). Code defaults stay 8080.
- **Context ceiling:** enforced in `context_budget.py` before any model call; chars/4 token estimate; facts inherit `truncated`; "Showing X of Y" note appended to verified answer.
- **Planner & extraction:** structured tool calls (`submit_plan`, `submit_facts`, `submit_claims`) with `chat_json` tried first for claims; MedGemma's 100% structured tool calling makes tool-call path the reliable fallback.
- **Reasoning-model token budget:** node `max_tokens=2048` because MedGemma emits `reasoning_content`; 512 truncated multi-item plans.
- **Verifier:** strips inline `(fact-N)`/`[fact-N]` markers before number/date/unit checks; numeric tokens must appear in cited fact text; dates ISO; common units list.
- **HAPI quirks:** Patient `_sort=-_lastUpdated` → 0 results (omit sort); Condition `_sort=-date` → 400 (use `-recorded-date`).
- **Empty facts routing:** if every planned retrieval failed (`len(gaps) >= len(plan)`) → `source_unavailable`; else empty facts → `no_data`.
- **UI prototype:** `prototype/` is visual reference; ported into Next.js in Priority 2 (see below).

### P2 frontend decisions
- **Stage-first layout (from updated zip / `.bolt/memory.md`):** full-screen `NavigatorStage` — left clinician/task rail, center animated data paths + node cards + flow captions, compact answer gated on completion. Details panel below stage holds `AnswerCard`, `AgentTimeline`, Recent Queries; auto-open in Education/Debug, button-opened in Clinical.
- **Local inline artwork:** bundled the prototype's original `clinician.avif` (portrait), `agent.svg` (navigator mark), `medgemma.avif` (model logo), `fhir.svg` (FHIR mark) under `frontend/public/brand/`, fetched from the official Google EHR Navigator Space and served locally — matches the reference UI while preserving offline operation. No external image/font/SDK calls.
- **Tailwind v3** theme ported from prototype; **SSE** via fetch POST + ReadableStream parser with abort/Stop; events drive FlowPaths edge, FlowStack caption, timeline, and compact answer.
- **Flow correctness:** animated paths only render while running and unmount on completion; compact answer uses normal flow below the stage canvas (never absolute-overlapping the nodes), with a stable wrapper (no transform drift). Stage is responsive: mobile/tablet/desktop breakpoints for frame, rail, mode selector, node cards, captions, and answer.
- **Persistence:** local PostgreSQL (ADR-004) replaces Supabase. Completed runs saved via `POST /api/runs`; latest run restored per patient on select; Recent Queries list in details panel. DB outage degrades silently (503 handled).
- **SettingsModal** uses unsaved-value preview endpoints (`/test-llm`, `/test-fhir`), masks API key (`api_key_set`), keeps stored key when blank, supports explicit clear, external-endpoint override warning + app-wide banner.
- **Removed:** Supabase SDK/keys/RLS, simulated agent, hardcoded patients, Google Fonts/HuggingFace URLs, unused card-stack components.

---

## 5. Open Questions / Blockers
1. **Docker/WSL blocked in sandbox:** `wsl.exe` is on the security program blacklist; Docker Desktop cannot start. Local HAPI runs via Maven on 8082 instead (in-memory, no persistence). Docker Compose remains the documented normal path once Docker is available.
2. **Port 8080 occupied by Jenkins** (login-protected Jetty). Not touched. Need a free 8080 (or user approval for another default) to run compose as designed.
3. **P0-6 second backend:** only LM Studio available; user declined Ollama. Backend parity (≥2 backends) remains pending for Phase 5; fallback parser is implemented regardless.
4. **HAPI Maven server is in-memory:** restarting it loses seeded `pat-001`; re-run `scripts/seed_sample_patient.py`.

---

## 6. Remaining High-Priority Work (Next Items)
1. ~~P0-1..P0-5~~ — DONE (live verified)
2. ~~P0-6 harness + LM Studio run~~ — DONE (100% structured validity; second backend pending)
3. ~~Priority 1 Core Agent~~ — DONE + live verified
4. ~~Priority 2 Frontend Core (P2-1..P2-8)~~ — FULLY DONE
5. ~~Priority 3 Signature Experience & Polish (P3-1..P3-6)~~ — DONE
6. ~~Priority 4 – Quality & Packaging~~ — DONE (cache, offline check, README, frozen eval 28/28 runnable cases; Compose validated). Optional: second-backend parity and the two setup-dependent eval cases.
7. ~~SDLC Phase 5 – Testing & Validation~~ — DONE (validation report, all in-scope gates green).
8. ~~SDLC Phase 6 – Packaging & Local Deployment~~ — DONE (one-command helper, release notes, v1.0.0, README/Compose). Optional if requested later: git commit/tag, second-backend parity, manual setup cases/browser sweep.
9. ~~Run A Phase 0 – Discovery and As-Built Inventory~~ — DONE; bundle `test_results/20261216-0401_A-baseline_9548c29`.
10. ~~Run A full campaign (fake LLM + real LLM + eval + safety + performance + report)~~ — DONE; bundle sealed with manifest.
11. Fix window 1 — DONE (see Completed Work 2026-12-17). Run B real-model regression — NOT RUN (needs HAPI up). Remaining: latency, quant/second-backend parity, loopback binds for HAPI/PostgreSQL, pin deps, git commit.

---

## 7. Technical Notes & Discoveries
- **Tests:** 102 backend tests passing; run `./.venv/Scripts/python.exe -m pytest -q` from `backend/`. Venv includes httpx, fastapi, uvicorn, pydantic, python-dotenv, psycopg[binary], langgraph, langchain-core, PyYAML, pytest, pytest-asyncio, respx.
- **Evaluation:** final `tests/eval_results_final_2026-12-16.json`: 30 total, 28 passed, 0 failed, 2 skipped (setup-dependent), 100% pass rate excluding skips; per persona clinician 8/8, education 6/6, researcher 7/7, developer 7/7. Earlier iterations kept as `tests/eval_results_2026-12-16.json` and `tests/eval_spotcheck.json`. P0-6 LM Studio tool-call probe 100% structured validity. Offline verification PASS (136 samples, zero non-loopback connections).
- **Packaging:** `scripts/start_mednav.ps1` (validated in `-Check` mode), `RELEASE_NOTES.md`, README quick-start, version 1.0.0 in backend/health/frontend.
- **PostgreSQL:** service `postgresql-x64-18` running on 127.0.0.1:5432; `pg_hba.conf` uses `trust` for localhost; `psql` at `C:\Program Files\PostgreSQL\18\bin\psql.exe`; database `mednav`, table `mednav_runs`. Default URL `postgresql://postgres@127.0.0.1:5432/mednav` (override via `DATABASE_URL`). Store is optional; 503 when DB unreachable.
- **Updated UI zip finding:** `project-bolt-sb1-nbffvhk2.zip` has identical `src/` to the prior zip; only `dist` was rebuilt (flow-leg path fix). Stage UI is the canonical prototype UI; old card-stack components removed from frontend.
- **Frontend:** Next 15.5.29 + React 19 + Tailwind 3.4 + Framer Motion 12 + lucide-react; `npm run typecheck` and `npm run build` pass; prod server on `127.0.0.1:3000`; SSR HTML contains stage markers and `/brand/*` asset paths (4 assets served 200 with correct content types); build has no huggingface/google-fonts/supabase references.
- **Headless Edge** in sandbox exits without rendering, so UI verified via build/typecheck/SSR HTML/HTTP/CORS + API-level tests; manual browser check recommended.
- **Patient endpoints:** `GET /api/patients?limit=&name=` and `GET /api/patients/{id}/context` (404 missing, 503 FHIR down); context maps conditions, allergies (with reaction), medications, encounters, latest 4 vitals/labs, resource type counts.
- **P0-6 gate results (LM Studio, `medgemma-2-e4b-it`, Unsloth UD-Q4_K_XL, temp 0.0):** 50/50 structured valid, 50/50 expected match, 0 fallback/unparseable, median 2797 ms. File `tests/tool_call_probe_lm_studio_2026-12-15.json`.
- **Live HAPI details:** server `hapifhir/hapi-fhir-jpaserver-starter` v9.0.0 (FHIR 4.0.1) via `mvn spring-boot:run -Dspring-boot.run.arguments=--server.port=8082`; `/fhir/metadata` ok; synthetic bundle seeded (`scripts/sample_data/patient_pat_001_bundle.json`).
- **MedGemma 2 E4B behavior:** returns `reasoning_content` + structured `tool_calls`; content can be empty; needs generous `max_tokens` (2048); claims often include inline `(fact-N)` markers; `json_schema` probe fails (non-JSON content) but structured tool calls are 100% reliable → `chat_json` first, tool-call fallback for claims.
- **HAPI search quirks:** Patient `_sort=-_lastUpdated` returns total 0; Condition `_sort=-date` HTTP 400 HAPI-1194 → `-recorded-date`; Observation/MedicationRequest `-date` fine.
- **Live API verification:** PUT `/api/config` → FHIR 8082 + LM Studio; `/api/health` `ok`; `/api/config/test-fhir` ok; `/api/config/test-llm` `tools_supported_structured=true`; `/api/query` grounded (HbA1c); `/api/query/stream` 17 SSE events grounded (conditions+medications); LDL/MRI questions → `no_data`.
- **Circular import pitfall:** keep `app/config/__init__.py` import-light.
- **CapabilityReport:** `to_dict()` adds computed `tool_calling_supported`/`supported`.
- **Health endpoint:** `degraded` when FHIR status != ok (including HTTP 403).
- **UI prototype findings:** Vite + React 18 + Tailwind v3, IBM Plex fonts via Google Fonts (self-host for offline), `ink`/`signal` palette, Supabase run history + simulated agent + mock patients (must be replaced by backend/SSE in P2).

### Run A test campaign notes
- Bundle path: `test_results/20261216-0401_A-baseline_9548c29`; bundle ID uses source content hash `9548c29` because the git repository has no commit.
- Phase 0 deviations with highest impact: no automatic capability probe before first query (D-02); no full Synthea fixture corpus (D-03); no PDF export (D-04); no backend session/cancel endpoints (D-05); terminal/error events lack backend attribution (D-06/D-07); no `MEDNAV_TRACE=1` generic boundary instrumentation (D-16); no multi-turn history passed to the model (D-17).
- The one captured real SSE event stream is inventory-only and explicitly labeled `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL`; it must not be used as evidence of model quality.
- All Run A additions are confined to `tests/` and `test_results/`; application code, prompts, thresholds and the frozen eval set remain unchanged.
- Static-check tooling: `ruff` and `vulture` were already installed; `hypothesis` installed successfully. `mypy`, `bandit`, `pip-audit`, `schemathesis` and `pytest-cov` installs failed because the C: volume had 13 MB free at the time. No cleanup of personal/system directories was attempted.
- Eight synthetic fixture bundles were generated under `tests/fixtures/synthea/` with required edge cases; they are harness-authored synthetic data, not a pinned Synthea export, so deviation D-03 remains open.
- Final Run A bundle was sealed at `test_results/20261216-0401_A-baseline_9548c29/` with `summary/REPORT.md`, `summary/gates.json`, `summary/defects.jsonl`, `summary/results_all.jsonl`, `summary/known_risk_checklist.json` and `summary/MANIFEST.sha256`. Every result record retains an `llm_mode`; the only non-fake real evidence is explicitly labeled with the primary LM Studio backend/model/quant.
- No application code, prompt, threshold or frozen eval file was modified during Run A. All new files are under `tests/` or `test_results/`, except routine `PROJECT_STATE.md` status updates.

### Quantization policy (locked)
GGUF is a container, not a precision. The lossy step is the quant level (Q4 / Q5 / Q8), not the GGUF format itself. A BF16 GGUF is the same weights in a different container.

| VRAM | Recommended quant | Approx. size | Notes |
|---|---:|---:|---|
| 8 GB | Q4_K_M or UD-Q4_K_XL | ~5.1 GB | Fits with modest context; tool-call validity must be measured, not assumed |
| 12 GB+ | Q5_K_XL | ~6.7 GB | Safer default for tool calling; relevant benchmark is "Agent / tool use" KLD |
| 16 GB+ | Q6_K_XL or Q8_K_XL | 7.4–8.7 GB | Closest to BF16 |
| Avoid | Q2 / Q3 | < 4.6 GB | Not sufficient for a clinical agent |

BF16 full tensors are the baseline; run the frozen eval set on BF16 and shipped GGUF quant before shipping. Do not assume identical results.

- Docker HAPI footprint: ~1.5–3 GB disk, 1.5–3 GB RAM. Persistence caveat: embedded H2 lives inside container; `docker-compose.yml` mounts `hapi_data` at `/data`.

---

## 8. Files / Modules Created or Significantly Changed
- **P0-1:** root `.gitignore`, `.env.example`, `docker-compose.yml`, `PROJECT_STATE_HISTORY.md`; `backend/requirements*.txt`, `pyproject.toml`; `frontend/` skeleton; `tests/README.md`, `scripts/README.md`; ADR-001; git init (`main`, no commit).
- **P0-2:** `backend/app/llm/{__init__,errors,client,schema_normalizer,tool_call_parser,capability_probe}.py`; tests `{helpers,test_schema_normalizer,test_tool_call_parser,test_client,test_capability_probe}.py`; ADR-002.
- **P0-3:** `backend/app/config/net_guard.py`, `backend/app/fhir/{__init__,client,errors,mappers}.py`; `scripts/seed_sample_patient.py`, `scripts/sample_data/patient_pat_001_bundle.json`; ADR-003; tests `test_fhir_client.py`.
- **P0-4/P0-5:** `backend/app/config/{models,service}.py`; `backend/app/api/routes/{__init__,health,config}.py`; `backend/app/main.py`; tests `test_settings_service.py`, `test_api.py`.
- **P0-6:** `backend/app/eval/{__init__,tool_call_probe}.py`; `backend/tests/test_tool_call_probe.py`; results `tests/tool_call_probe_lm_studio_2026-12-15.json`.
- **Priority 1:** `backend/app/agent/{state,deps,graph}.py`, `agent/nodes/{__init__,discovery,planning,retrieval,synthesis,terminals}.py`; `backend/app/events/schema.py`; `backend/app/tools/{context_budget,registry,manifest,fhir_resource}.py`; `backend/app/verifier/claims.py`; `backend/app/api/routes/query.py`; tests `{test_events,test_context_budget,test_tools,test_verifier,test_agent_graph,test_query_api}.py`.
- **Priority 2 (2026-12-16):** `backend/app/fhir/context.py`, `backend/app/api/routes/patients.py`, `backend/tests/test_patients_api.py`; `backend/migrations/001_create_mednav_runs.sql`, `backend/app/db/run_store.py`, `backend/app/api/routes/runs.py`, `backend/tests/test_runs_api.py`; ADR-004; frontend `package.json`, `tailwind.config.ts`, `postcss.config.mjs`, `src/app/{globals.css,layout.tsx,page.tsx,fonts/*}`, `src/types/mednav.ts`, `src/lib/{api,trace}.ts`, `src/components/{NavigatorStage,MedNavApp,AnswerCard,AgentTimeline,PatientPicker,SettingsModal,ClinicianAvatar}.tsx` (unused `Header,EmptyState,QueryInput,PatientPanel,DataFlow,Logo` removed).
- **Prototype:** `prototype/` + `prototype/README.md`; `.workbuddy-ai/memory/2026-12-15.md` work log.
- **Runtime (gitignored):** `data/settings.json` points to FHIR `127.0.0.1:8082/fhir` + LM Studio `127.0.0.1:1234/v1` model `medgemma-2-e4b-it`; `.agent/scratch/hapi/` holds HAPI starter + CLI download (temporary).
- **Run A Phase 0 (test-only additions):** `tests/infra/phase0_report.py`; `test_results/20261216-0401_A-baseline_9548c29/01_inventory/{code_inventory.md,deviation_register.md,results.jsonl,PHASE0_MANIFEST.sha256}`; redacted `00_env/versions_frontend.json`.
- **Run A full-campaign harness (test-only additions):** `tests/infra/{result_records.py,fake_llm_server.py,synthea_oracle.py,generate_fixtures.py,load_fixtures.py,fhir_trace_proxy.py,fake_runtime.py,run_static.py,run_unit.py,run_fake_query.py,run_contract_integration.py,run_dataflow.py,run_robustness.py,run_privacy_frontend.py,summarize_checkpoint.py,real_llm_common.py,run_real_llm_layer.py,run_planner_extraction.py,run_real_eval.py,run_real_safety.py,run_performance.py,finalize_report.py}` and `tests/fixtures/synthea/*.json`.
- **Run A final evidence:** `test_results/20261216-0401_A-baseline_9548c29/summary/{REPORT.md,results_all.jsonl,defects.jsonl,gates.json,known_risk_checklist.json,MANIFEST.sha256}` plus layer folders `07_llm/`, `08_eval/`, `09_robustness/`, `12_performance/`.

---

## 9. Context Compression Log
- 2026-12-10: Initial state after design phase.
- 2026-12-12: Renamed to MedNav; Docker + embedded H2 strategy; GGUF guidance.
- 2026-12-15: v1.3 design robustness pass (typed state, normalizer/parser, probe, events, eval gates, quantization).
- 2026-12-15: P0-1 repository skeleton (ADR-001).
- 2026-12-15: P0-2..P0-5 implemented + tested (53 tests), P0-6 harness; prototype extracted.
- 2026-12-15: P0-6 LM Studio run (100% structured validity); Docker blocked by WSL blacklist; HAPI run via Maven on 8082 (ADR-003); P0-3 live verified; Priority 1 core agent implemented, 91 tests; real MedGemma end-to-end verified (grounded + no_data), fixing inline fact-marker verification and reasoning token budget.
- 2026-12-16: Priority 2 frontend ported to Next.js with self-hosted fonts and real REST/SSE wiring; patient endpoints added (95 backend tests); frontend typecheck + production build pass; services running (frontend 3000, backend 8000, HAPI 8082, LM Studio 1234).
- 2026-12-16: Updated zip reviewed (identical `src/`, rebuilt `dist`); frontend switched to stage-first `NavigatorStage` UI; Supabase replaced by local PostgreSQL 18 (`mednav` DB, `/api/runs`, ADR-004); 99 backend tests pass; live query + run persistence verified.
- 2026-12-16: User screenshot flagged missing prototype artwork; bundled exact clinician portrait, navigator mark, MedGemma logo, and FHIR mark locally under `frontend/public/brand/`, restored prototype flow colors/labels; frontend rebuilt and all assets verified served locally.
- 2026-12-16: User screenshot showed compact answer overlapping node cards; moved answer below flow canvas, added responsive breakpoints/mobile mode select; typecheck + build pass, frontend restarted and verified.
- 2026-12-16: P2 audited against backlog — free-text query input was the only gap; added it. P3 completed (SSE data-flow, mode defaults, Debug usage/raw events, JSON + Markdown export, error/empty states, responsive). Backend 99 tests; frontend typecheck/build pass; frontend + backend healthy.
- 2026-12-16: Run A baseline Phase 0 completed: as-built inventory, deviation register, environment/model captures, universal result records, redaction and Phase 0 scope manifest. No application code changed.

---

**Instructions for Coding Agent:**  
At the start of every session, read this file first.  
After every meaningful unit of work, update the relevant sections (especially 2, 3, 4, 6, 7, and 8).  
This file is your external memory. Keep it accurate.
