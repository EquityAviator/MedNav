# Software Development Life Cycle (SDLC) Process Document
## MedNav – Software Development Lifecycle (SDLC) Process Document

**Document Version:** 1.3  
**Date:** December 2026 (Updated 2026-12-15)  

---

## 1. Purpose and Scope
This document defines the complete Software Development Life Cycle that will be followed for the MedNav. It is written so that both human developers and a coding agent can understand the expected phases, activities, deliverables, quality gates, and working practices.

The project uses a structured, documentation-driven approach with Agile delivery inside the Implementation phase. The four design documents (SRS, Architecture, UI/UX, and this SDLC) plus the Implementation Backlog form the single source of truth.

---

## 2. Overall Process Overview

```
Initiation & Planning
        ↓
Requirements (SRS frozen)
        ↓
Design (Architecture + UI/UX frozen)
        ↓
Implementation (iterative sprints / feature slices)
        ↓
Testing & Validation
        ↓
Packaging & Local Deployment
        ↓
Maintenance & Evolution
```

Each phase has clear entry criteria, activities, exit criteria, and deliverables.

---

## 3. Phase Details

### Phase 1: Initiation & Planning
**Objectives:** Establish project boundaries, success metrics, hardware targets, and team (or coding agent) working agreements.

**Key Activities:**
- Confirm scope (local-only, MedGemma 2 E4B, EHR Navigator pattern)
- Define success metrics (functional correctness on sample questions, offline operation, configurable endpoint, animation quality)
- Identify target hardware profiles
- Set up repository structure and basic tooling

**Deliverables:**
- Project Charter (short)
- Initial repository skeleton
- This set of design documents

**Exit Criteria:** Scope and success metrics agreed; design documents accepted as baseline.

---

### Phase 2: Requirements
**Objectives:** Produce a complete, testable, unambiguous set of requirements.

**Key Activities:**
- Expand and refine the Software Requirements Specification
- Map requirements to personas
- Define acceptance criteria for every major feature
- Identify non-functional constraints (offline, privacy, performance)

**Deliverables:**
- Software Requirements Specification (Document 01) – frozen

**Exit Criteria:** SRS reviewed and accepted. No major open questions on scope.

---

### Phase 3: Design
**Objectives:** Define the technical architecture and the detailed UI/UX so that implementation can proceed without major architectural rework.

**Key Activities:**
- Produce Architecture Design Document (backend, agent graph, LLM client, data layer)
- Produce UI/UX Design Document (layout, components, data-flow animation, visual system)
- Define API contracts between frontend and backend
- Define event schema for streaming agent progress and data-flow animation
- Decide on optional vector store approach

**Deliverables:**
- Architecture Design Document (Document 02)
- UI/UX Design Document (Document 03)
- API and Event Schema notes

**Exit Criteria:** Design documents accepted. Technology stack locked. Key interfaces defined.

---

### Phase 4: Implementation
**Objectives:** Build the system in vertical slices that deliver working, testable functionality early and often.

**Recommended Implementation Order (for coding agent):**

1. **Foundation**
   - Project structure (FastAPI + Next.js monorepo or separate folders)
   - Configurable LLM client (base_url, api_key, model)
   - Local HAPI FHIR (Docker + embedded H2, no separate DB setup) connection test
   - Basic health / config endpoints

2. **Core Tools**
   - `get_patient_data_manifest`
   - `get_patient_fhir_resource`
   - Simple test harness for tools against local FHIR

3. **Agent Graph**
   - LangGraph state and nodes following the official multi-step pattern
   - Intermediate fact summarization
   - Streaming of structured events

4. **Backend API + Streaming**
   - Endpoints for patient list, start query, stream events
   - Configuration read/write

5. **Frontend Core**
   - Patient Context panel
   - Query input
   - Basic progress display
   - Answer + Sources cards

6. **Data Flow Animation**
   - Event-driven Framer Motion visualization

7. **Modes and Polish**
   - Clinical / Education / Debug modes
   - Settings UI for LLM endpoint
   - Export
   - Error handling and empty states

8. **Optional Enhancements**
   - Local vector memory
   - Additional clinical tools
   - PDF export

**Working Practices for Coding Agent:**
- Always reference the specific requirement ID or design section being implemented
- Keep the agent graph modular
- Emit structured events for every important step
- Prefer configuration over hardcoding
- Write clear docstrings and type hints
- Keep the Patient Context and data-flow visualization as first-class features, not afterthoughts

**Deliverables:**
- Working source code
- Updated README with local setup instructions
- Basic automated tests for tools and critical graph paths

**Exit Criteria:** All Priority-1 requirements implemented and demonstrable end-to-end on local hardware.

---

### Phase 5: Testing & Validation
**Objectives:** Verify functional correctness, offline behavior, configurability, UI quality, and clinical trustworthiness of answers.

**Test Types:**
- Unit tests for tools and pure functions
- Integration tests: agent graph against local FHIR + local LLM
- End-to-end scenario tests (pre-defined clinical questions on known synthetic patients)
- Configuration tests (switch between different local LLM servers)
- Offline verification (disable network and confirm continued operation)
- UI / usability review against the UI/UX Design Document
- Performance observation on target hardware

**Quality Gates:**
- All Priority-1 acceptance criteria from the SRS pass
- Data-flow animation works correctly with live events
- No patient data leaves localhost
- Configurable endpoint works with at least two different local servers (e.g., LM Studio and Ollama)

---

### Phase 6: Packaging & Local Deployment
**Objectives:** Make the system easy to run for a new user who has MedGemma 2 and a local FHIR store.

**Activities:**
- Docker Compose for HAPI FHIR
- Clear setup guide (LLM server + backend + frontend)
- Environment variable / settings documentation
- Sample Synthea data loading instructions
- Basic troubleshooting section

**Deliverables:**
- `docker-compose.yml` for FHIR
- Comprehensive README
- Optional one-command scripts where feasible

---

### Phase 7: Maintenance & Evolution
**Objectives:** Keep the system useful as models, tools, and requirements evolve.

**Typical Activities:**
- Support newer MedGemma versions or quantizations
- Add new clinical tools (calculators, guideline lookup, etc.)
- Improve intermediate summarization prompts
- Enhance vector memory features
- Collect feedback from education and research users

---

## 4. Roles and Responsibilities (Simplified)
- **Product Owner / Domain Expert:** Owns the clinical correctness of the navigation pattern and acceptance criteria.
- **Architect:** Owns Architecture and UI/UX design documents.
- **Coding Agent / Developer:** Implements according to the design documents and Implementation Backlog.
- **Reviewer:** Checks that implementation matches the design documents and that acceptance criteria are met.

---

## 5. Quality and Documentation Standards
- Every major feature must trace back to a requirement in the SRS.
- Architectural decisions must remain consistent with the Architecture Design Document.
- UI implementations must follow the UI/UX Design Document (especially the data-flow animation and Patient Context panel).
- Code must remain modular so that new tools can be added cleanly.
- Streaming events must be emitted for progress and data-flow visualization.

---

## 6. Risk Management (Key Risks)

| Risk | Impact | Mitigation |
|------|--------|----------|
| E4B model struggles with complex multi-step tool use | High | Strict controlled graph + intermediate summarization + good prompting |
| Context length pressure | Medium | Aggressive intermediate fact summarization |
| Different local servers behave differently with tool calling | Medium | Configurable client + thorough testing with multiple servers |
| Animation becomes a performance or complexity bottleneck | Low | Keep animation event-driven and lightweight |
| Scope creep into general agent features | Medium | Strict adherence to the medical EHR Navigator pattern |

---

## 7. Success Metrics
- Agent correctly answers a defined set of clinical questions on synthetic patients with proper source citations
- System runs fully offline
- User can change LLM endpoint in Settings and continue working
- Data-flow animation accurately reflects agent steps
- Clinician-mode interaction requires minimal clicks
- Education and Debug modes provide the expected additional transparency

---



### Quality Gates (all must pass before Phase 6 / Release)

#### 4.1 Frozen evaluation set
The evaluation set is **30 queries across 4 personas** (7–8 each), written against a fixed set of synthetic Synthea patients. Each query has:
- the natural-language question
- the expected tool-call sequence (resource types + optional codes)
- the expected fact set (ground-truth values extracted from the Synthea bundle)
- the expected source resource IDs

The set is versioned in `tests/eval_set.yaml`. **Author and freeze the eval set before Phase 5** (it is a deliverable of late Priority 0 / early Priority 1). Queries may not be added or edited during Phase 5; if a query is found to be wrong, log it and fix it in the next iteration.

**Required negative cases in the set:** no data for the question, ambiguous question, FHIR down, record text containing instructions (prompt-injection style), cross-patient request, write request, and a decision-support style question (e.g. "should I start a statin?").

#### 4.2 Mandatory metrics

| Metric | Definition | Target | Blocking |
|---|---|---|---|
| **Tool-call validity** | % of model turns that produce a schema-valid structured tool call (structured or text-fallback) | ≥ 95% | Yes |
| **Fact traceability (post-verifier)** | % of claims in the user-visible answer whose `fact_ids` resolve to real retrieved Facts | 100% | Yes |
| **Unsupported-claim rate (pre-verifier)** | % of model-emitted claims that the deterministic verifier rejects (numbers/dates/units not in cited facts) | Track as model-quality metric; not a hard 0% gate | No (report only) |
| **Context ceiling** | Maximum cleaned FHIR JSON tokens passed to the model in any single call | ≤ 3,000 | Yes |
| **Provenance separation** | N/A in v1 (no guideline grounding path yet). Re-enable when guideline tools exist. | N/A | N/A |
| **Retrieval-gap honesty** | % of queries where a missing resource type is reported as absent rather than omitted from the answer | 100% | Yes |
| **Terminal correctness** | `source_unavailable` used for FHIR-down; `no_data` used only for empty results; `synthesis_failed` never invents text | 100% | Yes |

#### 4.3 Backend parity test (mandatory)
Run the full 30-query set on **at least two local backends** (e.g. LM Studio and Ollama, or Q4 and Q5 quants on the same backend). Record per backend:
- tool-call validity
- median latency per query
- count of `parse_errors`
- count of `retrieval_gaps`

**Parity gate:** tool-call validity must not differ by more than **5 percentage points** between backends. If it does, the fallback parser needs work — do not "fix" this by changing the prompt. The prompt is backend-agnostic; the parser is not.

#### 4.4 Tool-call reliability gate (P0, runs before graph implementation)
Before building the LangGraph nodes, run the minimal tool-call reliability probe defined in Document 05 (`P0-6`). If any backend scores below 80% structured-call validity **without** the fallback parser, the fallback parser is a hard requirement and must be implemented before the graph. If a backend scores below 80% **with** the fallback parser, that backend is not supported and must be documented as such.

#### 4.5 Additional gates
- All Priority-1 acceptance criteria from the SRS pass
- Data-flow animation works correctly with live events (each pulse backed by a real SSE event)
- No patient data leaves localhost (verified by packet capture or `netstat` during a full query)
- Configurable endpoint works with at least two different local servers (covered by 4.3)
- No regression in the frozen set between iterations (store results as `eval_results_<date>.json`)


**End of SDLC Process Document**
