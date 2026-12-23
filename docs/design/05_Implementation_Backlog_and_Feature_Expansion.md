# Implementation Backlog & Feature Expansion Document
## MedNav – Implementation Backlog and Feature Expansion

**Document Version:** 1.2  
**Date:** December 2026 (Updated 2026-12-15)  

This document serves two purposes:
1. Provides a concrete, prioritized Implementation Backlog that a coding agent can follow.
2. Captures researched, domain-appropriate additional features that fit the medical EHR Navigator pattern and can be added later without breaking the core architecture.

---

## 1. Guiding Principles for Implementation

- Follow the official MedGemma EHR Navigator multi-step pattern (manifest → identify relevant resources → targeted retrieval + intermediate summarization → final grounded synthesis).
- Keep the LLM client fully configurable (OpenAI-compatible).
- Emit structured events for every meaningful step so the frontend can drive the data-flow animation and progress timeline.
- Prefer intermediate clinical fact summaries over dumping raw FHIR into the context.
- Build the Patient Context panel and data-flow visualization as first-class features.
- Stay local and offline by design.

---

## 2. Prioritized Implementation Backlog

### Priority 0 – Foundation (Must be solid before agent work)
| ID | Item | Notes |
|----|------|-------|
| P0-1 | Repository structure | FastAPI backend + Next.js frontend (monorepo or clear separation) |
| P0-2 | Configurable LLM client | `base_url`, `api_key` (optional), `model`, temperature. Test against at least one local server |
| P0-3 | Local HAPI FHIR (Docker + embedded H2, no separate DB setup) connection | Docker Compose + basic patient list and resource read |
| P0-4 | Configuration service | Read/write settings for LLM and FHIR endpoints |
| P0-5 | Basic health and config API endpoints | |
| P0-6 | Tool-call reliability probe | Run 10 tool-call prompts × 5 trials on at least two backends (e.g. LM Studio Q4 and Ollama Q5). Record structured-call %, text-fallback %, unparseable %. If any backend < 80% without fallback, the fallback parser becomes a hard P0 dependency before the LangGraph nodes. Results go into `PROJECT_STATE.md` §7. |

### Priority 1 – Core Agent (The heart of the product)
| ID | Item | Notes |
|----|------|-------|
| P1-1 | Tool: `get_patient_data_manifest` | Returns available resource types + codes |
| P1-2 | Tool: `get_patient_fhir_resource` | Supports resource_type + optional code filter |
| P1-3 | LangGraph agent state definition | |
| P1-4 | Node: generate & execute manifest tool call | |
| P1-5 | Node: identify relevant resource types | |
| P1-6 | Loop: generate tool call → execute → intermediate fact summary | Critical for context control |
| P1-7 | Node: final synthesis with sources | |
| P1-8 | Structured event emission for every step | Powers both progress UI and data-flow animation |
| P1-9 | Streaming endpoint (SSE preferred) | Frontend consumes live events |

### Priority 2 – Frontend Core Experience
| ID | Item | Notes |
|----|------|-------|
| P2-1 | Patient Context panel (persistent) | Demographics + key info |
| P2-2 | Patient selector / search | |
| P2-3 | Query input + Ask action | |
| P2-4 | Live Agent Progress Timeline | Collapsible |
| P2-5 | Final Answer Card | |
| P2-6 | Sources Panel | Resource type + ID |
| P2-7 | Mode Switcher (Clinical / Education / Debug) | Changes information density |
| P2-8 | Settings UI for LLM + FHIR configuration | |

### Priority 3 – Signature Experience & Polish
| ID | Item | Notes |
|----|------|-------|
| P3-1 | Data Flow Animation component | Event-driven, Framer Motion, professional clinical style |
| P3-2 | Education mode defaults (expanded steps) | |
| P3-3 | Debug mode (raw tool calls, timing, etc.) | |
| P3-4 | Export (Markdown / JSON) | Question + Answer + Sources + optional steps |
| P3-5 | Error handling and empty states | Calm, recoverable |
| P3-6 | Basic responsive behavior | |

### Priority 4 – Quality & Packaging
| ID | Item | Notes |
|----|------|-------|
| P4-1 | End-to-end test scenarios on known synthetic patients | |
| P4-2 | Offline verification | |
| P4-3 | Docker Compose for HAPI FHIR | |
| P4-4 | Comprehensive local setup README | |
| P4-5 | SQLite caching for LLM responses | |

---

## 3. Researched Additional Features (Domain-Appropriate Expansion)

These features were evaluated against the following criteria:
- Fits the medical EHR navigation / clinical agent domain
- Compatible with local-only operation
- Adds real value for clinicians, students, or researchers
- Can be added without destroying the core controlled multi-step architecture

### 3.1 Strongly Recommended Near-Term Extensions

**A. Enhanced Intermediate Fact Cards**  
Instead of plain text summaries, structure intermediate facts as small clinical cards (e.g., “Lipid Panel – 2024-11-12”, key values highlighted). Improves scannability in Education mode.

**B. Clinical Timeline View (Optional Panel)**  
A simple chronological view of the key events/observations the agent actually retrieved. Helps both clinicians and students see the temporal picture.

**C. Uncertainty / Confidence Indication**  
When the retrieved data is sparse or conflicting, the final answer can include a short, honest note about limitations (e.g., “Only one lipid panel found in the available records”). This is more trustworthy than overconfident answers.

**D. Local Vector Memory (Optional)**  
- Store embeddings of intermediate summaries and final answers for the current patient/session.
- Enable “related previous findings” or simple semantic recall within the session.
- Foundation for later guideline grounding.
- Use LanceDB or Chroma (fully local).

**E. Export as Clinical Note Style**  
In addition to raw Markdown/JSON, offer a cleaner “Clinical Note” export format that a student or researcher might actually keep.

### 3.2 Valuable Medium-Term Features

**F. Additional Clinical Tools**
- Simple clinical calculators (e.g., eGFR, BMI, CHA₂DS₂-VASc) that the model can call when appropriate.
- The model decides when to call them; the tool executes deterministically.
- Matches the direction Google demonstrated with MedGemma 2 (code generation + tool use for scores).

**G. Guideline / Reference Grounding (Local)**  
- User can load local PDF or text guidelines into a vector store.
- Agent can optionally retrieve relevant passages and cite them alongside FHIR data.
- Completely offline.

**H. Multi-Turn Refinement**  
User can ask follow-up questions (“Show me the trend of those creatinine values”) while the agent reuses previously retrieved facts where possible and only fetches new data when needed.

**I. Batch / Research Mode (Later)**  
Run the same question across multiple synthetic patients and collect structured results. Useful for researchers and for testing agent robustness.

### 3.3 Features Explicitly Deferred or Rejected for Core Scope
- Free-form general agent behavior (rejected – this is a specialized medical navigator)
- Automatic write-back to the EHR without human approval
- Cloud LLM as the primary path
- Real patient data pipelines (system is designed for synthetic / controlled local data)
- Complex multi-agent debate systems (unnecessary complexity for this use case)

---

## 4. Event Schema Recommendation (for Animation + Progress)

The backend should emit events roughly in this shape so the frontend can drive both the timeline and the data-flow animation:

```json
{
  "event_id": "uuid",
  "timestamp": "ISO-8601",
  "type": "step_start" | "step_complete" | "flow" | "final" | "error",
  "step": "manifest" | "identify_resources" | "retrieve_resource" | "summarize_facts" | "final_synthesis",
  "direction": "fhir_to_model" | "model_to_fhir" | "model_to_answer" | null,
  "summary": "Human readable short description",
  "data": { ... optional structured payload ... }
}
```

This schema directly supports the high-quality animation the official demo demonstrated.

---

## 5. Suggested Definition of Done for Core Release

- Configurable OpenAI-compatible LLM endpoint works
- Full multi-step agent flow executes correctly on synthetic patients
- Intermediate fact summarization is used
- Sources are attached to the final answer
- Patient Context panel is persistent
- Data-flow animation reflects live agent steps
- Clinical / Education / Debug modes function
- System operates fully offline
- Basic export works
- Clear local setup documentation exists

---

## 6. Notes for the Coding Agent

When implementing:
1. Always prefer the controlled LangGraph multi-step pattern over open-ended ReAct loops.
2. Treat intermediate summarization as mandatory for quality with E4B-class models.
3. Make the data-flow animation a first-class citizen driven by real events.
4. Keep the LLM client configuration external and easy to change.
5. Reference the SRS requirement IDs and Architecture / UI design sections in commit messages or comments where helpful.
6. Do not invent clinical facts. The final answer must be grounded in retrieved data.

---

**End of Implementation Backlog & Feature Expansion Document**
