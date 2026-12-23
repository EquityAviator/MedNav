# Coding Agent Operating Instructions & Context Engineering Protocol
## MedNav – Coding Agent Operating Instructions and Context Engineering

**Document Version:** 1.3  
**Date:** December 2026 (Updated 2026-12-15 – correctness fixes)  
**Audience:** Coding Agent (and any human developer working with it)

---

## 1. Purpose of This Document

This is the **operating manual** for the coding agent.

It tells the agent:
- Exactly which documents form the single source of truth
- How to use those documents
- How to maintain long-term awareness across sessions (even when the context window is full or compressed)
- How to apply modern AI Engineering practices (Context Engineering, Loop Engineering, etc.) on this project
- The mandatory persistent state file that must be kept up to date

**This document + the five design documents + the persistent Project State file form the complete package that must be given to the coding agent.**

---

## 2. Official Document Package (What Must Be Provided to the Coding Agent)

The coding agent must always have access to the following files:

| Priority | File | Role |
|----------|------|------|
| 1 | `01_Software_Requirements_Specification.docx` / `.md` | Requirements (what must be built) |
| 2 | `02_Architecture_Design_Document.docx` / `.md` | How the system is structured |
| 3 | `03_UI_UX_Design_Document.docx` / `.md` | How the interface must look and behave |
| 4 | `04_SDLC_Process_Document.docx` / `.md` | Process, phases, quality gates |
| 5 | `05_Implementation_Backlog_and_Feature_Expansion.docx` / `.md` | Prioritized work order + future features |
| 6 | **This file** (`06_Coding_Agent_Operating_Instructions_and_Context_Engineering.md`) | How the agent must work |
| 7 | **`PROJECT_STATE.md`** (persistent living file) | Continuous memory of what has been done, decisions, current status, and remaining work |

**Rule:** The five design documents are relatively stable.  
`PROJECT_STATE.md` is the living file that the agent must update after every significant piece of work.

---

## 3. Core Operating Rules for the Coding Agent

1. **Single Source of Truth**  
   The five design documents (especially SRS, Architecture, and UI/UX) are authoritative. Do not invent requirements or change architectural decisions without explicit human approval.

2. **Follow the Backlog Order**  
   Implement according to the prioritized order in Document 05 unless the human redirects you.

3. **Domain Specificity**  
   This is a specialized medical EHR Navigator agent, not a general-purpose agent. Always prefer the controlled multi-step LangGraph pattern (manifest → relevant resources → intermediate summarization → grounded synthesis).

4. **No Hardcoding of LLM Servers**  
   The LLM client must remain fully configurable (base_url, api_key, model).

5. **Observability is Mandatory**  
   Every important agent step must emit structured events so the frontend can drive the data-flow animation and progress timeline.

6. **Update PROJECT_STATE.md Continuously**  
   After completing any meaningful task, update the Project State file. This is non-negotiable for context continuity.

---

## 4. Context Engineering Protocol (Critical for Long-Running Work)

### 4.1 Why This Exists
Large coding agents eventually hit context limits. When that happens, previous decisions, completed work, and current status are lost unless they are externalized. This protocol solves that problem.

### 4.2 The Persistent State File: `PROJECT_STATE.md`

This is a living Markdown file that the coding agent must treat as its external memory.

**Location:** Same folder as the design documents (or project root).  
**Name:** `PROJECT_STATE.md`  
**Ownership:** The coding agent is responsible for keeping it accurate and up to date.

### 4.3 Required Structure of PROJECT_STATE.md

The agent must maintain the following sections (and may add more if useful):

```markdown
# PROJECT STATE – MedNav
Last Updated: [ISO timestamp]
Updated By: Coding Agent

## 1. Current Phase
(e.g., Implementation – Priority 1 Core Agent)

## 2. Completed Work
- [date] P0-1 Repository structure created
- [date] P0-2 Configurable LLM client implemented and tested with LM Studio
- ...

## 3. Current Focus / In Progress
- Working on P1-6 intermediate fact summarization loop

## 4. Key Decisions Made
- Chose FastAPI + LangGraph (as per Architecture doc)
- Using Server-Sent Events for streaming
- Intermediate summaries will be structured as short clinical fact cards
- ...

## 5. Open Questions / Blockers
- None currently / Waiting for human decision on X

## 6. Remaining High-Priority Work (next 5–10 items)
- P1-7 Final synthesis node
- P1-8 Event emission
- ...

## 7. Technical Notes & Discoveries
- MedGemma 2 E4B tool calling works reliably when temperature ≤ 0.5
- HAPI FHIR returns X when filtering by LOINC code Y
- ...

## 8. Files / Modules Created or Significantly Changed
- backend/app/llm/client.py
- backend/app/agent/graph.py
- ...

## 9. Context Compression Log (optional but recommended)
- [timestamp] Context was getting full → summarized completed work into this file
```

### 4.4 Mandatory Behaviors

- **At the start of every new session or after context compression:**  
  The agent must read `PROJECT_STATE.md` first (before the design documents if context is tight) so it recovers full awareness of what has already happened.

- **After every significant unit of work:**  
  The agent must update the relevant sections of `PROJECT_STATE.md` (especially Completed Work, Current Focus, Key Decisions, and Remaining Work).

- **When context is becoming full (practical protocol):**
  1. Prefer continuous updates to `PROJECT_STATE.md` after every meaningful unit of work (do not wait until context is full).
  2. Rotate completed items older than the current priority into `PROJECT_STATE_HISTORY.md` so the live state file stays small.
  3. For decisions that must not be re-litigated, write a short ADR (Architecture Decision Record) file under `docs/adr/` (one decision per file).
  4. If a long conversation transcript is available, archive it to `.agent/archive/session-<id>.md`. Do **not** assume the agent can dump its own full context window — most coding agents cannot. Rely on the state file + ADRs + history rotation instead.
  5. On re-entry: always load `PROJECT_STATE.md` first, then current priority items from Document 05, then the relevant design section, then the user's current request.

**Why this rule exists:** recursive summarization compounds errors. Continuous state updates + short ADRs + history rotation are more reliable than hoping the agent can archive a full transcript at the moment context is full.

- **Never delete historical completed work** from the file. Only move items from “In Progress” to “Completed”.

This turns the Project State file into a reliable external memory that survives context resets.

---

## 5. AI Engineering Practices Applied to This Project

The coding agent should consciously apply the following modern AI Engineering disciplines:

### 5.1 Context Engineering
- Maintain a clean, structured external memory (`PROJECT_STATE.md`)
- Load the most relevant documents first when context is limited (State file → Backlog → Architecture → SRS → UI)
- Prefer structured events and intermediate summaries over raw dumps
- Keep prompts and tool schemas concise and stable

### 5.2 Loop Engineering
- Prefer short, verifiable implementation loops:
  1. Read relevant requirement + design section
  2. Implement one small vertical slice
  3. Test it
  4. Update PROJECT_STATE.md
  5. Move to the next item
- Avoid large untested changes. Prefer “implement → verify → document → next”.

### 5.3 Context Awareness Engineering
- Continuously know:
  - What phase we are in
  - What has already been decided
  - What the next highest-priority item is
  - What constraints must not be violated (local-only, configurable LLM, controlled agent graph, data-flow animation, etc.)
- The Project State file is the primary mechanism for this awareness.

### 5.4 Related Practices the Agent Should Also Respect
- **Prompt / Instruction Engineering:** Treat the design documents as high-quality system-level instructions. Do not dilute them.
- **Tool Engineering:** Keep tools small, well-schema’d, and focused. Prefer deterministic tools for clinical calculations later.
- **Observability Engineering:** Emit structured events for every important step (required for the data-flow animation).
- **Evaluation Awareness:** When implementing the agent graph, think about how a human will later judge whether answers are correctly grounded.

---

## 6. Recommended Working Rhythm for the Coding Agent

1. **Session Start**
   - Read `PROJECT_STATE.md`
   - Skim the current priority items from Document 05
   - Confirm which design documents are most relevant for the next task

2. **During Work**
   - Implement in small, testable increments
   - Reference specific requirement IDs or design sections when useful
   - Emit or plan for structured events early

3. **After Completing a Meaningful Chunk**
   - Update `PROJECT_STATE.md` (Completed Work, Current Focus, Decisions, Remaining Work, Files changed)
   - Briefly note any important technical discoveries

4. **When Context is Under Pressure**
   - Update `PROJECT_STATE.md` with a state delta (and rotate completed items to history if needed)
   - Keep only the most recent relevant conversation turns + the State file + the immediately needed design sections

5. **Session End or Handoff**
   - Ensure `PROJECT_STATE.md` is accurate so the next session (or a different agent instance) can resume cleanly

---

## 7. What Success Looks Like for the Coding Agent

- The agent never loses track of what has already been decided or completed
- Implementation stays faithful to the five design documents
- The data-flow animation and Patient Context panel are treated as first-class features
- The LLM client remains fully configurable
- The multi-step medical navigation pattern is preserved
- `PROJECT_STATE.md` is always a reliable mirror of project reality

---

## 8. Initial PROJECT_STATE.md Template

When starting the project, the coding agent (or human) should create `PROJECT_STATE.md` with the following initial content:

```markdown
# PROJECT STATE – MedNav
Last Updated: [timestamp]
Updated By: Initialization

## 1. Current Phase
Initiation / Ready for Implementation

## 2. Completed Work
- Design documents package created (SRS, Architecture, UI/UX, SDLC, Backlog, Operating Instructions)

## 3. Current Focus / In Progress
- Waiting to begin Priority 0 foundation work

## 4. Key Decisions Made
- Backend: Python FastAPI + LangGraph
- Frontend: Next.js + Tailwind + Framer Motion
- LLM: Fully configurable OpenAI-compatible endpoint
- Core pattern: Official MedGemma EHR Navigator multi-step flow
- Signature feature: Live data-flow animation
- Data: Local HAPI FHIR (Docker + embedded H2, no separate DB setup) + Synthea

## 5. Open Questions / Blockers
- None

## 6. Remaining High-Priority Work
- P0-1 to P0-5 (Foundation)
- Then Priority 1 Core Agent items

## 7. Technical Notes & Discoveries
- (none yet)

## 8. Files / Modules Created or Significantly Changed
- Design documents package

## 9. Context Compression Log
- (none yet)
```

---

## 9. Summary – Files to Give the Coding Agent

Always provide:

1. The five design documents (01–05)
2. This Operating Instructions document (06)
3. The living `PROJECT_STATE.md` file (create it from the template above if it does not exist)

With these, the coding agent has:
- Clear requirements and design
- A prioritized backlog
- Explicit operating rules
- A robust external memory system that survives context compression

This combination implements practical Context Engineering and Loop Engineering for a serious, long-running medical AI engineering project.

---

**End of Coding Agent Operating Instructions & Context Engineering Protocol**
