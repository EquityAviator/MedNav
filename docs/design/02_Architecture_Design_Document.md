# Architecture Design Document
## MedNav – Architecture Design Document

**Document Version:** 1.3  
**Date:** December 2026 (Updated 2026-12-15 – correctness fixes)  
**Status:** Approved Design Baseline  

---

## 1. Introduction and Goals

### 1.1 Purpose
This document defines the complete technical architecture for the MedNav. It covers system structure, component responsibilities, data flow, technology choices, key design decisions, security/privacy considerations, and deployment topology.

### 1.2 Architectural Goals
1. **Fully local and offline** after model + data load
2. **Domain-specific medical agent** following the official MedGemma EHR Navigator multi-step pattern
3. **Configurable LLM endpoint** (any OpenAI-compatible server)
4. **Transparent and observable** agent execution (required for clinical trust and education)
5. **Professional clinical UI** with high-quality data-flow visualization
6. **Modular and extensible** tool and graph design
7. **Reliable performance** on consumer hardware with quantized MedGemma 2 E4B

### 1.3 Key Design Principles
- Controlled multi-step workflow over free-form agent loops (matches official demo and improves reliability with smaller models)
- Intermediate fact summarization to keep context manageable for E4B-class models
- Clear separation of concerns: UI, Orchestration, Tools, LLM Client, Data
- Configuration over hardcoding (especially for the LLM endpoint)
- Observability first – every important step emits events that the frontend can visualize

---

## 2. High-Level System Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        Next.js Frontend (React)                             │
│  - Patient Context Panel                                                    │
│  - Query Input                                                              │
│  - Live Agent Progress + Data Flow Animation (Framer Motion)                │
│  - Answer Card + Sources                                                    │
│  - Mode Switcher (Clinical / Education / Debug)                             │
│  - Settings (LLM Endpoint Configuration)                                    │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │ REST + SSE / WebSocket
┌───────────────────────────────▼─────────────────────────────────────────────┐
│                     FastAPI Backend (Python)                                │
│  ┌─────────────────────┐  ┌──────────────────────┐  ┌────────────────────┐ │
│  │  Session Manager    │  │  Agent Orchestrator  │  │  Config Service    │ │
│  │  + Event Streamer  │  │  (LangGraph)         │  │  (LLM + FHIR)      │ │
│  └─────────────────────┘  └──────────┬───────────┘  └────────────────────┘ │
│                                      │                                      │
│  ┌───────────────────────────────────▼───────────────────────────────────┐  │
│  │                    Configurable LLM Client                            │  │
│  │         (OpenAI-compatible: base_url, api_key, model)                 │  │
│  └───────────────────────────────────────────────────────────────────────┘  │
│                                      │                                      │
│  ┌───────────────────────────────────▼───────────────────────────────────┐  │
│  │                       Tool Execution Layer                            │  │
│  │  - get_patient_data_manifest                                          │  │
│  │  - get_patient_fhir_resource                                          │  │
│  │  - (Future tools: clinical calculators, etc.)                         │  │
│  └───────────────────────────────────┬───────────────────────────────────┘  │
└──────────────────────────────────────┼──────────────────────────────────────┘
                                       │
                    ┌──────────────────▼──────────────────┐
                    │     Local HAPI FHIR R4 (Docker, embedded H2 database) + Synthea synthetic data       │
                    │     (Docker) + Synthea Data         │
                    └─────────────────────────────────────┘

Optional:
┌──────────────────────────────┐
│  Local Vector Store          │
│  (LanceDB / Chroma)          │
│  - Session summaries         │
│  - Future guideline store    │
└──────────────────────────────┘
```

---

## 3. Technology Stack Justification

| Layer | Technology | Rationale |
|-------|------------|---------|
| Frontend | Next.js 15 (App Router) + TypeScript + Tailwind CSS + Framer Motion | Best combination for professional clinical UI + complex animated data-flow visualization. React ecosystem is mature for this class of application. |
| Backend API | FastAPI (Python) | Excellent async support, automatic OpenAPI docs, perfect fit for streaming agent events, and natural home for LangGraph. |
| Agent Framework | LangGraph + LangChain Core | Official demo uses LangGraph. Provides precise control over the multi-step medical workflow, state management, and streaming. Far more reliable than free-form ReAct for this domain. |
| LLM Client | openai Python library (or httpx) pointed at configurable base_url | Works with LM Studio, Ollama, vLLM, Unsloth, llama.cpp, etc. without code changes. |
| FHIR | HAPI FHIR R4 (Docker) + Python requests / fhir.resources | Standard, fully local, realistic FHIR behavior. |
| Caching | SQLite (LLM cache + optional session) | Simple, local, sufficient. |
| Vector (Optional) | LanceDB or Chroma | Lightweight, fully local, good for future semantic features. |
| Animation | Framer Motion | High-quality, controllable animations for the data-flow visualization that the official demo showcases. |

**Why Python backend instead of full Next.js / Node?**
- LangGraph and the medical tool-calling patterns are significantly more mature and better documented in Python.
- FHIR handling, intermediate summarization logic, and clinical post-processing are more natural in Python.
- The official Google implementation and most high-quality medical agents in this space are Python-based.
- Next.js remains the frontend and can still host simple API routes if needed, but the heavy agent logic belongs in FastAPI.

---

## 4. Detailed Component Design

### 4.1 Frontend (Next.js)
**Major Components:**
- `PatientContextPanel` – Always visible left panel
- `QueryInput` – Large, focused clinical question input
- `AgentProgressTimeline` – Step-by-step progress with expandable details
- `DataFlowAnimation` – Animated visualization of EHR ↔ Model traffic (inspired by official demo ArrowFlow)
- `AnswerCard` – Clean final answer presentation
- `SourcesPanel` – Clickable / expandable source references
- `ModeSwitcher` – Clinical / Education / Debug
- `SettingsModal` – LLM endpoint configuration (Base URL, API Key, Model, Temperature)

**State Management:** React state + context or Zustand for session and configuration. Streaming events update the progress and animation in real time.

### 4.2 Backend – Agent Orchestrator (LangGraph)

**Typed State Object (mandatory):**
```python
from typing import TypedDict, Annotated, Literal
import operator

class PlanItem(TypedDict):
    resource_type: str          # e.g. "Observation"
    filter_code: str | None     # e.g. LOINC code, or None
    rationale: str              # short reason the planner selected this type

class Fact(TypedDict):
    fact: str                   # the extracted clinical fact, one sentence
    source_id: str              # FHIR resource id
    source_type: str            # FHIR resourceType
    provenance: Literal["record", "guideline"]
    truncated: bool             # True if the source bundle was pre-truncated

class AgentState(TypedDict):
    # conversation
    messages: Annotated[list, operator.add]
    patient_id: str
    question: str
    # discovery
    manifest: dict | None                    # {resource_type: count} + patient demographics
    manifest_error: str | None
    # planning
    plan: list[PlanItem]
    plan_valid: bool
    current_index: int
    # retrieval + fact extraction
    retrieved_facts: Annotated[list[Fact], operator.add]
    retrieval_gaps: Annotated[list[str], operator.add]   # resource types that timed out or errored
    parse_errors: Annotated[list[str], operator.add]     # schema/parse failures to surface in Debug mode
    raw_resource_ids: Annotated[list[str], operator.add] # ids already fetched, prevents re-fetch
    # synthesis
    final_answer: str | None
    sources: Annotated[list[dict], operator.add]         # [{resource_type, resource_id, label}]
    answer_state: Literal["pending", "grounded", "no_data", "source_unavailable", "synthesis_failed"]
    # observability
    current_step: str
    backend: str                             # resolved backend that served the last call
    trace: Annotated[list[dict], operator.add]           # one dict per node execution
```

**Core Nodes (aligned with official demo + robustness):**
1. `generate_manifest_tool_call` — emits the `get_patient_data_manifest` tool call
2. `execute_manifest_tool` — runs the tool, writes `manifest` or `manifest_error`
3. `identify_relevant_resource_types` — planner; emits `plan: list[PlanItem]`
4. `validate_plan` — **deterministic, non-LLM node.** Checks every `resource_type` in `plan` exists in `manifest` with count > 0. Sets `plan_valid`. Routes to `clarify` if invalid.
5. `generate_resource_tool_call` (loop) — emits one `get_patient_fhir_resource` call for `plan[current_index]`
6. `execute_resource_tool` (loop) — runs the tool, appends to `raw_resource_ids`, adds to `retrieval_gaps` on timeout/error
7. `summarize_retrieved_facts` (loop) — extracts `Fact` objects from **only the bundle just retrieved**, appends to `retrieved_facts`. **Context ceiling enforcement (code, not prompt):**
   1. Request with `_sort=-date` and a bounded `_count` (and follow paging only if still under budget).
   2. Strip `meta`, `text.div`, and bulky extensions from each resource.
   3. Count tokens of the cleaned bundle. If still above 3,000 tokens, keep the most recent entries until under the ceiling.
   4. Set `truncated: true` on every `Fact` extracted from a truncated bundle.
   5. Surface truncation in the final answer (e.g. "Showing the 20 most recent of N observations").
   The model never sees a raw bundle above the ceiling.
8. `advance_or_synthesize` — increments `current_index`; routes to `generate_resource_tool_call` until `current_index == len(plan)`, then routes to `final_synthesis`
9. `final_synthesis` — combines `retrieved_facts` into `final_answer`; sets `answer_state` to `grounded` if at least one fact exists, else routes to `no_data`
10. `no_data` — sets `answer_state = "no_data"` and emits a structured "no matching records" response. **Never calls the model for synthesis.**
11. `source_unavailable` — sets `answer_state = "source_unavailable"`. Used when the FHIR server is unreachable or returns a hard error (distinct from empty results).
12. `synthesis_failed` — sets `answer_state = "synthesis_failed"`. Returns the raw `retrieved_facts` with a banner; never fabricates.
13. `clarify` — sets `answer_state = "pending"` and returns a structured request for the user to narrow the query. Reached when `plan_valid == False`.

**Conditional routing summary:**

| Condition | From node | To node |
|---|---|---|
| `manifest_error is not None` | `execute_manifest_tool` | `source_unavailable` |
| `plan_valid == False` | `validate_plan` | `clarify` |
| `current_index < len(plan)` | `advance_or_synthesize` | `generate_resource_tool_call` |
| `current_index == len(plan)` and `len(retrieved_facts) > 0` | `advance_or_synthesize` | `final_synthesis` |
| `current_index == len(plan)` and `len(retrieved_facts) == 0` | `advance_or_synthesize` | `no_data` |
| Tool execution raised or timed out | `execute_resource_tool` | `summarize_retrieved_facts` with empty bundle (gap recorded) |
| Synthesis model call failed | `final_synthesis` | `synthesis_failed` |

**Terminal nodes (distinct messages):**
- `no_data` → "No matching records found for this question in the selected patient."
- `source_unavailable` → "The local FHIR server could not be reached or returned an error. Check the FHIR connection."
- `synthesis_failed` → Show the raw `retrieved_facts` list with a "Synthesis unavailable" banner. Never fabricate an answer.
- `clarify` → Ask the user to narrow the query.

**Rule:** Terminal states are graph nodes and state fields, not prompt instructions. The system is built to be honest rather than to synthesize from an empty or failed fact set.

**Streaming:** Each node emits structured events that the FastAPI layer forwards to the frontend via Server-Sent Events. These events drive both the progress timeline and the data-flow animation.

### 4.3 Configurable LLM Client

```python
class ConfigurableLLMClient:
    def __init__(
        self,
        base_url: str,          # e.g. http://localhost:1234/v1
        api_key: str | None,    # optional; local servers usually ignore
        model: str,             # exact model identifier from the server
        temperature: float = 0.4,
        max_tokens: int = 2048,
    ):
        ...
    async def chat(self, messages, tools=None, ...):
        # OpenAI-compatible POST /v1/chat/completions
```

Configuration is stored in a local settings file or environment and can be updated from the UI without restart in most cases.

#### 4.3.1 Schema normalization (mandatory, runs before every model call)

Small local models misread certain JSON Schema constructs. Before any request, the client runs every tool schema through a normalizer that:

- **Strips unsupported keywords.** Remove `anyOf`, `oneOf`, `allOf`, `$ref`, `definitions`, `patternProperties`, `dependentRequired`. A 4B-class model will not parse them and will either skip the tool or hallucinate a call.
- **Flattens anyOf alternatives into a single type.** If a parameter accepts `string | null`, emit `"type": "string"` and add the parameter to `required` only if it was required before normalization. The null case is handled in the tool implementation, not in the schema.
- **Verifies type and required.** Every parameter must have an explicit `type`. Every tool must have a `required` array (may be empty).
- **Caps description length.** Tool descriptions longer than 200 characters are truncated with an ellipsis. Long descriptions consume context and do not improve small-model tool selection.
- **Logs the normalized schema** to the trace for Debug mode inspection.

Do **not** skip normalization. It is the difference between roughly 78% and 95% tool-call validity on E4B-class models.

#### 4.3.2 Tool-call fallback parser (mandatory, runs after every model call)

LM Studio, Ollama, and vLLM do not always serialize `tool_calls` identically. The client must handle three output shapes:

| Shape | Detection | Handling |
|---|---|---|
| Structured | `response.choices[0].message.tool_calls` is non-empty | Use as-is |
| Text-serialized JSON | `tool_calls` empty, `content` contains a JSON object with `name` and `arguments` keys | Parse and construct a synthetic tool call |
| Unparseable | `tool_calls` empty, `content` is prose or malformed JSON | Append the raw content to `parse_errors`, retry once with a narrowed instruction |

**Fallback parsing procedure:**
```python
async def _extract_tool_call(response, tool_schemas):
    msg = response.choices[0].message
    if msg.tool_calls:
        return msg.tool_calls[0], "structured"
    # Attempt text fallback
    content = msg.content or ""
    candidates = _find_json_objects(content)   # scan for { ... } balanced blocks
    for obj in candidates:
        if isinstance(obj, dict) and "name" in obj and "arguments" in obj:
            if obj["name"] not in tool_schemas:
                continue                        # unknown tool -> ignore, do not execute
            args = obj["arguments"]
            if isinstance(args, str):
                args = json.loads(args)
            return SyntheticToolCall(name=obj["name"], arguments=args), "text_fallback"
    return None, "unparseable"
```

**Retry with narrowing** (runs once, only on unparseable):
Append a system message: "Your previous response did not contain a valid tool call. Return only a tool call for one of: <list of tool names>. Do not include prose." Then re-invoke. If the second attempt is also unparseable, record both responses in `parse_errors` and route to `clarify`.

**Security rule:** the fallback parser must validate the parsed `name` against the declared tool schema list before execution. A model cannot invoke a tool that was not declared, even if it emits a valid-looking JSON object.

#### 4.3.3 Startup capability probe (mandatory)

Before the first query in a session, the client sends a minimal probe:

- `POST /v1/chat/completions` with a single user message ("respond with the word ok")
- `POST /v1/chat/completions` with one trivial tool schema and a message that should trigger it ("call the echo tool with the value 'test'")

The probe records three booleans:

- `api_reachable`
- `tools_supported_structured` (response has non-empty `tool_calls`)
- `tools_supported_text_fallback` (response parses via the fallback parser)

If `api_reachable == False`, the settings UI shows a connection error before any query is attempted. If both tool-support flags are false, the backend is marked unsupported and the user is shown a clear message listing tested-working backends.

This is the concrete mechanism that makes "configurable endpoint" safe.

### 4.4 Tool Layer
Tools are pure functions with clear JSON schemas. They receive the FHIR base URL from configuration. New tools are registered in a simple registry and wired into the graph.

### 4.5 Data Flow Animation Support & Event Schema

The backend emits structured events of the form:
```json
{
  "event_id": "uuid",
  "timestamp": "ISO-8601",
  "type": "step_start" | "step_complete" | "flow" | "final" | "error",
  "step": "manifest" | "identify_resources" | "retrieve_resource" | "summarize_facts" | "final_synthesis",
  "direction": "fhir_to_model" | "model_to_fhir" | "model_to_answer" | null,
  "backend": "lm_studio" | "ollama" | "vllm" | "cloud" | "custom",
  "backend_model": "medgemma-2-e4b",
  "summary": "Human readable short description",
  "data": { }
}
```

The `backend` field is **required** for evaluation attribution. The same graph can run against multiple backends; the trace must record which one served each call. The backend value is derived by the client from the configured `base_url` host (mapped to a known label, falling back to `custom`).

The frontend uses these events to drive Framer Motion animations showing packets of data moving between visual representations of the EHR system and the model.

### 4.6 Fixed Port Assignments (to avoid collisions)

| Service | Port | Notes |
|---|---|---|
| FastAPI backend | `127.0.0.1:8000` | Primary API + SSE |
| Next.js frontend | `127.0.0.1:3000` | Dev server |
| HAPI FHIR | `127.0.0.1:8080` | `http://127.0.0.1:8080/fhir` |
| LM Studio (typical) | `127.0.0.1:1234` | OpenAI-compatible |
| Ollama | `127.0.0.1:11434` | OpenAI-compatible at `/v1` |
| vLLM | `127.0.0.1:8001` | Use 8001 to avoid collision with FastAPI |
| llama.cpp server | `127.0.0.1:8081` | Use 8081 to avoid collision with HAPI |
| Unsloth (typical) | `127.0.0.1:8888` | |

All services bind to `127.0.0.1` by default. CORS must only allow the frontend origin.


---

## 5. Data Architecture

- **FHIR Store**: HAPI FHIR R4 running in Docker. Base URL configurable (default `http://localhost:8080/fhir`).
- **Cache**: SQLite database for LLM responses (keyed by prompt hash + model) and optional session history.
- **Vector Store (Optional)**: LanceDB collection storing embeddings of intermediate summaries and final answers for the current patient/session. Used for future “related previous findings” or guideline features.
- **Configuration**: Local JSON or SQLite settings table.

---

## 6. Security and Privacy

- All network traffic stays on localhost (FHIR, LLM server, frontend ↔ backend).
- No external calls after initial setup.
- Patient data never leaves the machine.
- Optional local authentication can be added later for multi-user machines.
- Settings (especially API keys) are stored locally and never logged in plain text.

### 6.1 Localhost-only enforcement (code-level)

NFR offline/privacy is enforced in code, not only documented:
- Default bind address for backend is `127.0.0.1`.
- Non-loopback `base_url` (LLM) or FHIR URL is **blocked** unless the user explicitly enables an "Allow external endpoints" override in Settings (persistent banner shown when enabled).
- CORS is locked to the frontend origin.
- The public `hapi.fhir.org` endpoint and any cloud LLM preset are available only when the override is enabled.
- Packet capture / `netstat` during a normal query must show no non-loopback connections when the override is off.


---

## 7. Deployment Topology

**Recommended local development / single-user setup:**
1. Start HAPI FHIR via Docker Compose
2. Load Synthea patients
3. Start local LLM server (LM Studio / Ollama / etc.) with MedGemma 2 E4B
4. Start FastAPI backend
5. Start Next.js frontend

A single `docker-compose.yml` can bring up HAPI + (optionally) the backend. The LLM server is intentionally left outside Docker so the user can use their preferred local UI (LM Studio, etc.).

---

## 8. Key Design Decisions Summary

| Decision | Choice | Reason |
|----------|--------|--------|
| Agent Framework | LangGraph (controlled graph) | Matches official demo, higher reliability with E4B, better observability |
| Backend Language | Python / FastAPI | Best ecosystem for LangGraph + medical tooling |
| Frontend | Next.js | Professional UI + excellent animation support |
| LLM Integration | Configurable OpenAI-compatible | Maximum flexibility across local servers |
| Context Control | Intermediate fact summarization | Essential for smaller local models |
| Visualization | Event-driven data-flow animation | Clinical trust + educational value (inspired by Google demo) |

---

## 9. Extensibility Points
- New tools: register schema + implementation → add node or reuse existing tool node
- New modes: frontend mode switcher + optional different prompting
- Vector features: enable optional memory node
- Clinical calculators: add as tools that the model can call when appropriate

---

## 10. Optional Upgrade Path: LiteLLM Gateway

The current design uses a direct OpenAI-compatible client, which covers LM Studio, Ollama, vLLM, Unsloth, llama.cpp server, and any other OpenAI-shaped endpoint. This is sufficient for v1 and is the recommended configuration.

LiteLLM is a drop-in proxy that maps a single OpenAI-format alias to 100+ providers including Anthropic, Gemini, Bedrock, etc. It should be introduced **only** when one of these conditions is met:

1. A non-OpenAI-shaped provider must be supported (Anthropic, Gemini, Bedrock).
2. Automatic fallback across providers is required (e.g., local model fails → cloud with explicit user opt-in).
3. Centralized cost and token tracking across multiple users is needed.

When adopted, the migration is config-only:
- Set `base_url` to the LiteLLM proxy (e.g. `http://localhost:4000/v1`).
- Configure `config/gateway.yaml` with model aliases.
- No changes to the agent graph, tools, or prompts.

**Decision rule:** do not add LiteLLM during v1. The direct client is simpler, has fewer failure modes, and is easier for the coding agent to debug. Revisit only when one of the three conditions above is true.

---

**End of Architecture Design Document**
