# MedNav against the 8-layer build spec: step-0 audit and build plan

Date: 2026-12-18 · Source spec: "Medical AI agent: 8-layer build spec (MedGemma + FHIR)" · Audit: read-only, done while Run C was running · Code: commit `bb6f02b` plus the uncommitted `no_data` fix

## 1. Status table (spec step 0)

| Layer | Status | Evidence | Biggest gap |
|---|---|---|---|
| 1. Model call | **Partial (~70%)** | `backend/app/llm/client.py:73-389`, `agent/gateway.py:27-147`, `agent/llm_calls.py`, `config/models.py:142-192` | No token streaming; default temperature 0.4; no backoff on timeouts; no image input; no `LLMClient` interface |
| 2. Clinical system prompt | **Partial (~35%)** | Inline prompts in `planning.py`, `retrieval.py`, `synthesis.py`; code safety screen `agent/guards.py:125-278`; verifier `verifier/claims.py` | No versioned prompt files, no prompt version logged; no refusal for "diagnose" / "prognosis" |
| 3. Guideline RAG | **Missing** | `state.py` allows `provenance: "guideline"`, but nothing produces it | Whole layer |
| 4. FHIR tools | **Partial (read ~60%)** | `tools/registry.py`, `tools/fhir_resource.py`, `fhir/facts.py`, `fhir/client.py` (GET-only) | No named per-type tools; no plan-length cap; no draft writes; no MCP |
| 5. SMART on FHIR | **Missing** | No auth code; `/api/query` takes `patient_id` from the body | Whole layer |
| 6. Guardrails | **Partial** | Injection, other-patient, advice, write, ambiguous screens (`guards.py`); verifier requires citations | **No emergency / self-harm detection**; FHIR `note` text reaches the model unmarked; no identifier redaction |
| 7. Cache + router | **Partial; differs from spec by owner decision (D3)** | `cache/sqlite_cache.py`, `llm/client.py:132-253`; code router `agent/router.py` | Cache stores replies built from patient data (spec: never) |
| 8. Audit + evals | **Partial** | Per-node trace in API payload; PostgreSQL run history; frozen eval set + 12-layer protocol harness in `tests/infra/` | No prompt version / cache hit / per-call latency in trace; no FHIR AuditEvent; runs saved by the UI, not the backend; **no CI** |

Cross-cutting rules: decision support only, ground every fact, exact values copied verbatim, read-only — **met**. Emergencies first — **missing**. "AI-generated decision support" label on every answer — **missing** (UI shows "synthetic record · not medical advice"). Least privilege — **partial** (the model cannot choose the patient, but there is no sign-in).

## 2. Where the spec conflicts with MedNav's own requirements

These need an owner decision; the default in the right column is what I will build unless told otherwise.

| # | Spec says | MedNav requirement / fact | Default I will follow |
|---|---|---|---|
| D1 | Hosted MedGemma endpoint by default | SRS: fully offline, no patient data leaves the machine | Keep local LM Studio; hosted only through the existing `allow_external_endpoints` opt-in |
| D2 | A separate "MedGemma implementation" client | SRS: any OpenAI-compatible server | One client plus a **MedGemma profile** (reasoning-off, pre-fill, stop tokens) |
| D3 | Never cache an answer that used patient data | Every MedNav model call contains patient data; the cache turned on today stores it unencrypted | **Decided 2026-12-19: keep the cache on by default** (owner choice, for latency on repeated questions). The spec-compliant version (off by default, `general`-scope only) was built and reverted. `LLM_CACHE_ENABLED=0` still turns it off |
| D4 | MCP server over FHIR | Tools run in-process; the graph, not the model, picks tools (SRS: no free-form ReAct) | Named tool wrappers now; MCP only as an optional stdio add-on if an outside client needs it |
| D5 | Draft writes with clinician sign-off | SRS: read-only; eval case category `write_request` expects a refusal | **Decided 2026-12-18: stay read-only.** Drafts are built together with per-identity access (C6), not before |
| D6 | SMART on FHIR with the EHR's identity provider | Single-user local app, HAPI without auth | Local Keycloak on 127.0.0.1, backend as the policy point, behind `AUTH_MODE=none` default |
| D7 | Small model for simple tasks | Simple questions already skip the model entirely (code router + templates) | Keep code routing; small-model tier optional and low priority (one GPU) |
| D8 | Clinician-reviewed eval suite in CI | `tests/eval_set.yaml` is frozen | New safety cases go in a **separate** `tests/safety_set.yaml`; frozen set unchanged unless you approve v1.3 |

## 3. Build plan (after Run C completes)

Every item ships with tests and an off switch, per spec rule 3. "Eval risk" = whether it can move the frozen eval results; any item marked medium/high gets a full eval re-run compared against Run C.

### Milestone A — working assistant (layers 1, 2)

| Item | Size | Flag | Eval risk |
|---|---|---|---|
| A1 `LLMClient` Protocol in `llm/base.py`; MedGemma profile | S | – | none |
| A2 Transport retry with jittered backoff for timeouts and 5xx; forced-timeout test reaching an honest terminal | S | `LLM_TRANSPORT_RETRIES` | none |
| A3 Per-call usage, latency, cache hit and model in the trace and run store | S | – | none |
| A4 Default temperature 0.4 → 0.0 for plain callers (agent nodes already use 0.0) | S | config | low |
| A5 Versioned prompts: `backend/app/prompts/*.md` + `version.json`, loader, version in every trace entry (= roadmap Q4) | S | – | high (prompt text) |
| A6 Refusals for diagnose / prognosis / dose change, pointing to the treating clinician | S | `GUARDRAILS_V2` | medium |
| A7 Token streaming for synthesis (= roadmap L4) | M | `LLM_STREAM_ENABLED` | none |

### Milestone B — grounded and connected (layers 3, 4)

| Item | Size | Flag | Eval risk |
|---|---|---|---|
| B1 Named tools (`search_observations`, `search_conditions`, … `patient_summary`, `get_report`) wrapping the existing FHIR tool | S | – | none |
| B2 Plan cap `MAX_PLAN_ITEMS=4` + LangGraph `recursion_limit` | S | config | low |
| B3 Guideline RAG: `rag/store.py` (SQLite FTS5, optional local embeddings via LM Studio `/v1/embeddings`), `rag/ingest.py` with versioned upsert and a no-PHI check, `rag/retrieve.py` with "not covered", a `retrieve_guidelines` graph branch, guideline citations labelled apart from record citations | L | `GUIDELINES_ENABLED=0` | none while off |
| B4 Draft writes — **deferred**: built with C6 per-identity access, so only identities whose scope allows writes can draft | M | `DRAFTS_ENABLED=0` | conflicts with `write_request` cases |
| B5 Optional MCP stdio server over the tool registry | S–M | `MCP_SERVER_ENABLED=0` | none |

### Milestone C — safe for clinical staff (layers 5, 6)

| Item | Size | Flag | Eval risk |
|---|---|---|---|
| C1 **Emergency / self-harm screen** that runs first, with a fixed urgent-care and human-handoff reply | S | `GUARDRAILS_V2` | none (no current case mentions it); adds a new answer state to API and UI |
| C2 Mark FHIR text fields as untrusted: delimit the bundle, "data, not instructions" in prompts, scan `note`/`text`/`valueString` for injection, log blocked attempts | S | `GUARDRAILS_V2` | medium (prompt text) |
| C3 Output check for diagnosis, dose-change and order wording | S | `GUARDRAILS_V2` | low |
| C4 Identifier redaction in logs and exports (`guardrails/config.yaml`) | M | config | none |
| C5 "AI-generated decision support" label on every answer, plus `ai_generated: true` in the payload | S | – | none |
| C6 SMART on FHIR: `auth/scopes.yaml`, `auth/smart.py` (discovery, PKCE, JWT check), `auth/session.py` (server-side refresh token), per-request bearer token in the FHIR client, local Keycloak in docker-compose, tests that patient A's token cannot read B | L | `AUTH_MODE=none` default | none while off |

### Milestone D — production ready (layers 7, 8)

| Item | Size | Flag | Eval risk |
|---|---|---|---|
| D-1 ~~Cache policy to spec~~ **dropped 2026-12-19 by owner decision D3**: off by default, `cache_scope` tag per call site, only `general` cacheable, guideline-version in the key; eval/dev harness may turn it on for synthetic data | S | `LLM_CACHE_ENABLED` | latency baselines change |
| D-2 Backend saves every run (not the UI); `conversation_id` on requests | M | – | none |
| D-3 Append-only audit table for every patient-data read; optional FHIR `AuditEvent` POST (the first FHIR write, so its own allow-list) | M | `AUDIT_ENABLED` | none |
| D-4 JSON logs with PHI redaction (= roadmap V3) | S | – | none |
| D-5 CI tier 1 (static, unit, fake-model layers) on every change; real-model eval on a self-hosted runner | M | – | none |
| D-6 `tests/safety_set.yaml`: emergency, note injection, cross-patient token, units cases | S | – | none (separate file) |

## 4. Suggested order

The spec says build in layer order. Two items are safety fixes that cost little and close real gaps, so I propose doing them first inside Milestone A's window:

1. ~~D-1 cache policy~~ (dropped: owner keeps cache on, see D3)
2. C1 emergency screen
3. Milestone A (A1–A7)
4. Milestone B (B1–B3; B5 after decision D4; B4 moves to C6)
5. Milestone C (C2–C6)
6. Milestone D (D-2–D-6)

After each milestone: full test suite, then the real-model eval compared against Run C.

## 5. Decisions needed from you

1. ~~D5 — drafts~~ Decided: read-only now. Per-identity access (clinician, student, researcher, developer, admin, each with its own scopes) is the planned direction; draft writes are revisited in that same work.
2. D6 — is a local Keycloak acceptable for sign-in, or is there an existing identity provider?
3. D8 — approve a separate `tests/safety_set.yaml` for the new safety cases?
4. Knowledge sources for layer 3 — which guidelines/protocols go in `data/guidelines/`?
