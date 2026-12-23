# Software Requirements Specification (SRS)
## MedNav – Local EHR Navigator Agent (MedGemma 2 Powered)

**Document Version:** 1.3  
**Date:** December 2026 (Updated 2026-12-15)  
**Status:** Baseline for Development  
**Classification:** Design Document for Coding Agent  

---

## 1. Introduction

### 1.1 Purpose
This Software Requirements Specification (SRS) defines the complete functional, non-functional, interface, data, and constraint requirements for the **MedNav**.  

The system is a domain-specific clinical agent that intelligently navigates patient Electronic Health Records stored in FHIR R4 format. It is powered by MedGemma 2 (primarily the E4B variant) running fully locally through any OpenAI-compatible endpoint (LM Studio, Ollama, vLLM, Unsloth, llama.cpp server, etc.).  

The agent follows the proven multi-step pattern demonstrated in Google’s official MedGemma EHR Navigator Agent:  
1. Discover available data (manifest)  
2. Identify relevant FHIR resource types  
3. Retrieve only the necessary resources with targeted filters  
4. Extract and summarize key clinical facts at each step  
5. Synthesize a grounded final answer with explicit source references  

This is **not** a general-purpose agent. It is a specialized medical information retrieval and synthesis system designed for clinical, educational, and research use on synthetic or locally controlled patient data.

### 1.2 Scope
**In Scope:**
- Fully offline / local operation after initial model and data setup
- Configurable OpenAI-compatible LLM endpoint (no hardcoded LM Studio or any single provider)
- Multi-step LangGraph agent following the official discovery → retrieval → summarization pattern
- Local HAPI FHIR R4 server running in Docker with embedded H2 database (no separate database setup required) and Synthea-generated synthetic patients
- Professional clinical user interface built with Next.js
- High-quality animated visualization of data flow (EHR ↔ Tools ↔ Model ↔ Answer)
- Clinical, Education, and Debug modes
- Optional local vector store for session memory and future extensions
- Export of conversation + sources

**Out of Scope (for initial release):**
- Real patient data handling (system is designed for synthetic / de-identified local data only)
- Write operations to the EHR (read-only navigator)
- Cloud LLM endpoints as default
- Production clinical decision support claims (system is a research / educational / prototype tool)

### 1.3 Definitions and Acronyms
| Term | Definition |
|------|------------|
| EHR | Electronic Health Record |
| FHIR | Fast Healthcare Interoperability Resources (R4) |
| MedGemma 2 E4B | Compact MedGemma 2 model (~4.5B effective parameters) suitable for local hardware |
| Manifest | Summary of available FHIR resource types and codes for a patient |
| Tool Calling | Structured function calling performed by the model |
| Intermediate Summarization | Extracting key clinical facts after each resource retrieval to control context size |
| OpenAI-compatible | Any server exposing `/v1/chat/completions` (and optionally tools) endpoint |

### 1.4 References
- Google Health AI Developer Foundations – MedGemma 2 documentation
- Official EHR Navigator Agent Colab and Hugging Face Space
- HL7 FHIR R4 specification
- LangGraph documentation
- Synthea synthetic patient generator

---

## 2. Overall Description

### 2.1 Product Perspective
The system consists of three major layers:

1. **Frontend (Next.js)** – Professional clinical interface with patient context, query input, live agent progress, data-flow animation, answer card, and sources.
2. **Backend (FastAPI + LangGraph)** – Agent orchestration, tool execution, configurable LLM client, session management, and caching.
3. **Data Layer** – Local HAPI FHIR R4 server + optional local vector store (LanceDB/Chroma) + SQLite cache.

### 2.2 Product Functions (High-Level)
- Select a synthetic patient
- Ask natural language clinical questions about the patient’s record
- Watch the agent discover available data, decide what to retrieve, fetch it, summarize it, and produce a final grounded answer
- View intermediate steps and data-flow animation
- Switch between Clinical / Education / Debug modes
- Export the interaction

### 2.3 User Personas and Characteristics

| Persona | Primary Goals | Key Requirements |
|---------|---------------|------------------|
| **Clinician / Doctor** | Rapid, trustworthy answers with clear sources | Minimal clicks, clear citations, calm professional UI, low cognitive load |
| **Medical Student / Trainee** | Understand how the agent reasons and learns from records | Visible intermediate steps, educational explanations, ability to inspect tool calls |
| **Clinical Researcher** | Reproducible queries, exportable results, transparency | Full trace export, consistent behavior, batch potential later |
| **Developer / System Builder** | Extend tools, debug agent behavior, test new models | Full debug mode, configurable LLM endpoint, modular tool registry, logging |
| **System Administrator** | Reliable local deployment | Simple configuration of LLM endpoint and FHIR URL, clear resource requirements |

### 2.4 Constraints
- Must run fully offline after model and FHIR data are loaded
- Must not transmit patient data to any external service
- Must support any OpenAI-compatible local server
- Must follow the official multi-step EHR navigation pattern (not free-form ReAct)
- UI must be professional clinical software, not a generic chatbot
- Primary target hardware: 16 GB+ system RAM; optional GPU strongly recommended

### 2.5 Assumptions and Dependencies
- User will run a local OpenAI-compatible server (LM Studio, Ollama, etc.) with MedGemma 2 E4B (or compatible quant)
- Local HAPI FHIR server will be started via Docker using the official image (`hapiproject/hapi:latest` or equivalent)
- The Docker image includes an embedded H2 database — **no separate database installation or configuration is required**
- Synthetic data generated by Synthea will be used for development and demonstration
- Alternative for early testing only: public server `https://hapi.fhir.org/baseR4` (not the primary target)
- Browser is modern (Chrome, Firefox, Edge, Safari recent versions)

---

## 3. Specific Requirements

### 3.1 Functional Requirements

#### FR-1: Patient Selection and Context
- FR-1.1 The system shall allow the user to select a patient by ID or by searching available patients in the local FHIR store.
- FR-1.2 Once selected, the system shall display a persistent Patient Context panel showing demographics and key summary information.
- FR-1.3 The selected patient context shall remain active across multiple queries in the same session until changed or cleared.

#### FR-2: Natural Language Query Interface
- FR-2.1 The user shall be able to enter free-text clinical questions.
- FR-2.2 The system shall support multi-turn conversation while maintaining patient context.
- FR-2.3 Example questions relevant to the selected patient shall be suggested.

#### FR-3: Core Agent Orchestration (Mandatory Flow)
The agent **must** follow this controlled multi-step process (aligned with the official Google demo):

1. Confirm / extract patient ID
2. Call `get_patient_data_manifest`
3. Analyze the manifest and identify relevant FHIR resource types for the question
4. For each relevant resource type (or filtered subset), generate and execute a targeted tool call
5. After each retrieval, produce an intermediate clinical fact summary
6. After all relevant data is collected, synthesize the final answer
7. Attach explicit source references (resource type + ID where available)

- FR-3.1 Intermediate steps shall be streamable to the frontend for live visualization.
- FR-3.2 The final answer must be grounded only in the retrieved data.
  - Empty `retrieved_facts` → structured `no_data` response ("No matching records found…"). Never call the model for synthesis.
  - FHIR unreachable / hard error → structured `source_unavailable` response (distinct message; do not say "no records").
  - Synthesis model failure → return the raw `retrieved_facts` list with a "Synthesis unavailable" banner (`synthesis_failed`). Never fabricate an answer.
  - Final synthesis should emit structured **claims**, each linked to one or more `fact_ids`. A deterministic verifier checks numbers, dates, and units against the cited facts and strips or flags unsupported claims. The pre-verifier rate is the model-quality metric; the post-verifier answer is what the user sees.

#### FR-4: Tool Layer
- FR-4.1 `get_patient_data_manifest(patient_id)` – Returns available resource types and codes present for the patient.
- FR-4.2 `get_patient_fhir_resource(patient_id, resource_type, code_filter?)` – Retrieves filtered FHIR resources.
- FR-4.3 Tools shall be registered in a modular registry so new clinical tools can be added later without rewriting the core graph.
- FR-4.4 All tools operate only against the configured local FHIR base URL.

#### FR-5: Configurable LLM Client
- FR-5.1 The system shall accept configuration for:
  - Base URL (e.g., `http://localhost:1234/v1`)
  - API Key (optional, empty for most local servers)
  - Model name
  - Temperature and other sampling parameters
- FR-5.2 The same client shall work with LM Studio, Ollama, vLLM, Unsloth server, llama.cpp server, and any other OpenAI-compatible endpoint.
- FR-5.3 Configuration shall be editable from the UI (Settings) and persisted locally.

#### FR-6: Answer Presentation and Sources
- FR-6.1 Final answer shall be presented in a clear clinical card.
- FR-6.2 Sources used shall be listed with resource type and identifier.
- FR-6.3 In Education/Debug mode, intermediate fact summaries and tool calls shall be inspectable.

#### FR-7: Data Flow Visualization
- FR-7.1 The UI shall display an animated visualization showing the movement of data between the FHIR system, the tool layer, the model, and the final answer.
- FR-7.2 The animation shall update in real time as the agent progresses through its steps (matching the spirit of the official Google demo).

#### FR-8: Modes
- FR-8.1 **Clinical Mode** – Clean, minimal, answer-focused interface.
- FR-8.2 **Education Mode** – Intermediate steps and reasoning visible by default.
- FR-8.3 **Debug Mode** – Full tool calls, prompts, raw outputs, timing, and token usage visible.

#### FR-9: Session and Export
- FR-9.1 User can start a new session or clear context.
- FR-9.2 Conversation + intermediate steps + sources can be exported (Markdown / JSON / PDF).

#### FR-10: Optional Vector Memory
- FR-10.1 System may maintain a local vector store of previous intermediate summaries and final answers for the current patient (or session).
- FR-10.2 This is optional and disabled by default in the first release.

### 3.2 Non-Functional Requirements

| ID | Category | Requirement |
|----|----------|-------------|
| NFR-1 | Offline | 100% offline after model and FHIR data are loaded |
| NFR-2 | Privacy | No patient data leaves the local machine |
| NFR-3 | Performance | First meaningful progress indicator < 3–5 seconds; complete multi-step answer typically under 60–90 seconds on recommended hardware with Q4 quant |
| NFR-4 | Reliability | Graceful error handling if FHIR server is unreachable or model fails |
| NFR-5 | Usability | Clinician can complete a typical query with ≤ 3 interactions after patient selection |
| NFR-6 | Extensibility | New tools can be added by registering them and updating the graph nodes |
| NFR-7 | Configurability | LLM endpoint fully configurable without code changes |
| NFR-8 | Accessibility | WCAG 2.1 AA target |
| NFR-9 | Hardware | Minimum 12–16 GB system RAM; 8 GB+ VRAM GPU recommended for comfortable speed |

### 3.3 Interface Requirements
- Frontend: Next.js application communicating with FastAPI backend via REST + Server-Sent Events (or WebSocket) for streaming agent events.
- Backend exposes clear API endpoints for patient list, start session, submit query, stream events, get configuration, update configuration.
- FHIR client talks only to the configured local FHIR base URL.

### 3.4 Data Requirements
- Local HAPI FHIR R4 server (Docker, embedded H2 database, no separate DB setup)
- Synthea-generated patients loaded into the FHIR store
- SQLite for LLM response caching and optional session persistence
- Optional LanceDB / Chroma for vector memory

### 3.5 Constraints and Quality Attributes
- All medical claims in the final answer must be traceable to retrieved FHIR data.
- The system shall never invent clinical facts not present in the retrieved resources.
- Temperature and prompting shall be tuned for clinical reliability over creativity.

---

## 4. Acceptance Criteria (Selected Examples)

1. User selects a patient and asks “What were the most recent lipid panel and complete blood count results and their dates?”  
   → Agent correctly discovers Observations, retrieves relevant labs, summarizes values + dates, and cites the Observation resources.

2. User changes the LLM Base URL in Settings to a different local server (e.g., from LM Studio to Ollama) and the agent continues to work without code changes.

3. In Education mode, the user can see each intermediate fact summary and the final synthesis.

4. Data-flow animation visibly shows activity moving between FHIR and the model as steps execute.

5. System works completely offline (network disabled after initial load).

6. Export produces a readable Markdown or PDF containing the question, answer, and sources.

---

## 5. Future Considerations (Not in Initial Scope)
- Write operations with human-in-the-loop approval
- Clinical score calculators as additional tools
- Guideline grounding via local vector store
- Multi-patient comparison mode
- Batch querying for research

---

**End of Software Requirements Specification**
