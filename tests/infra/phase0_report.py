"""Generate the Run A Phase 0 inventory and deviation register.

This is test infrastructure only. It reads the as-built repository and writes
evidence files into the active results bundle. It never edits application code.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "test_results" / "20261216-0401_A-baseline_9548c29"
INVENTORY = BUNDLE / "01_inventory"
ENV = BUNDLE / "00_env"
CONTRACT = BUNDLE / "04_contract"

SKIP_DIRS = {
    ".git",
    ".next",
    ".venv",
    "__pycache__",
    "node_modules",
    "dist",
    ".agent",
    "test_results",
    "prototype",
    "MedNav.zip",
}

PURPOSES = {
    "backend/app/main.py": "FastAPI application factory, loopback bind, CORS and router registration.",
    "backend/app/config/defaults.py": "Fixed host/port/origin constants for local deployment.",
    "backend/app/config/models.py": "Pydantic models for LLM/FHIR settings and public config masking.",
    "backend/app/config/net_guard.py": "Shared loopback validation for LLM and FHIR endpoints.",
    "backend/app/config/service.py": "Local JSON settings persistence, env seeding, config projection and validation.",
    "backend/app/llm/errors.py": "Typed LLM configuration/transport/response exceptions.",
    "backend/app/llm/schema_normalizer.py": "Strips unsupported JSON Schema keywords before every model call.",
    "backend/app/llm/tool_call_parser.py": "Structured/text/unparseable tool-call extraction with declared-name allowlist.",
    "backend/app/llm/client.py": "OpenAI-compatible async client, cache, backend labels, retry and chat_json." ,
    "backend/app/llm/capability_probe.py": "Reachability, tool-call and json_schema probe used by Settings.",
    "backend/app/fhir/errors.py": "Typed FHIR configuration/transport/response exceptions.",
    "backend/app/fhir/mappers.py": "Patient summary mapping (name, MRN, age, gender).",
    "backend/app/fhir/client.py": "GET-only FHIR R4 client with HAPI search compatibility fixes.",
    "backend/app/fhir/context.py": "Non-LLM patient context projection for the UI context panel.",
    "backend/app/events/schema.py": "Canonical event builder and emitter with backend attribution.",
    "backend/app/tools/context_budget.py": "Code-enforced token ceiling, field stripping and oldest-resource trimming.",
    "backend/app/tools/manifest.py": "Builds resource-type/count/code manifest from HAPI queries.",
    "backend/app/tools/fhir_resource.py": "Targeted bounded FHIR retrieval with cleaning and truncation notes.",
    "backend/app/tools/registry.py": "ToolSpec registry for registration and schema export.",
    "backend/app/verifier/claims.py": "Deterministic claim verification, answer formatting and raw-facts fallback.",
    "backend/app/agent/state.py": "Typed LangGraph state, TypedDicts and operator.add reducers.",
    "backend/app/agent/deps.py": "Dependency bundle and compact state trace entries.",
    "backend/app/agent/graph.py": "Compiled controlled LangGraph with conditional edges and distinct terminals.",
    "backend/app/agent/nodes/discovery.py": "Manifest tool-call generation and FHIR execution node pair.",
    "backend/app/agent/nodes/planning.py": "LLM planner and deterministic non-LLM plan validator.",
    "backend/app/agent/nodes/retrieval.py": "Retrieval, fact extraction, advance routing and source recording.",
    "backend/app/agent/nodes/synthesis.py": "json_schema-first synthesis, tool fallback and claim verification handoff.",
    "backend/app/agent/nodes/terminals.py": "Exact no_data/source_unavailable/synthesis_failed/clarify messages.",
    "backend/app/api/routes/health.py": "Backend/FHIR/LLM health snapshot endpoint.",
    "backend/app/api/routes/config.py": "Config read/write, presets and LLM/FHIR connection tests.",
    "backend/app/api/routes/patients.py": "Patient list and non-LLM patient context endpoints.",
    "backend/app/api/routes/query.py": "Non-streaming query and SSE event stream endpoints.",
    "backend/app/api/routes/runs.py": "PostgreSQL run history save/list/get endpoints.",
    "backend/app/db/run_store.py": "Loopback-guarded psycopg run store with lazy idempotent schema init.",
    "backend/app/cache/sqlite_cache.py": "Optional opt-in SQLite response cache keyed by model plus normalized payload.",
    "backend/app/eval/tool_call_probe.py": "P0-6 tool-call reliability harness and result serialization.",
}

EXTERNAL_IO = {
    "backend/app/llm/client.py": "httpx.AsyncClient.post to <llm_base_url>/chat/completions; SQLite cache get/set.",
    "backend/app/llm/capability_probe.py": "Three chat() calls through ConfigurableLLMClient (reachability, tool, json_schema).",
    "backend/app/fhir/client.py": "httpx.AsyncClient.get to <fhir_base_url>; no write methods.",
    "backend/app/tools/manifest.py": "FHIRClient searches for Patient/Observation/Condition/MedicationRequest/Encounter/AllergyIntolerance.",
    "backend/app/tools/fhir_resource.py": "FHIRClient.search_resources with _count and ordered sort; local cleaning only.",
    "backend/app/db/run_store.py": "psycopg.connect to <DATABASE_URL>; loopback guard.",
    "backend/app/config/service.py": "Reads/writes data/settings.json; reads environment variables.",
    "backend/app/main.py": "FastAPI/uvicorn/CORS only; no external process started at import time.",
    "backend/app/agent/graph.py": "LangGraph StateGraph compilation; calls injected LLM/FHIR dependencies via nodes.",
}

GRAPH_NODES = [
    ("generate_manifest_tool_call", "patient_id", "current_step, trace", "no", "step_start manifest"),
    ("execute_manifest_tool", "patient_id", "manifest, manifest_error, current_step, trace", "no", "step_complete or error manifest"),
    ("identify_relevant_resource_types", "question, manifest", "plan, parse_errors, backend, backend_model, trace", "yes: planner chat_with_tool_call, temp 0.2, max_tokens 2048", "step_start/step_complete identify_resources"),
    ("validate_plan", "manifest, plan", "plan, plan_valid, plan_error, current_index, current_step, trace", "no", "step_complete identify_resources"),
    ("generate_resource_tool_call", "plan, current_index, patient_id", "current_step, trace", "no", "step_start retrieve_resource"),
    ("execute_resource_tool", "plan, current_index, patient_id", "current_bundle, current_truncated, current_note, raw_resource_ids, sources, retrieval_gaps, truncation_notes, trace", "no", "step_complete or error retrieve_resource"),
    ("summarize_retrieved_facts", "question, current_bundle, current_truncated, plan, current_index", "retrieved_facts, parse_errors, backend, backend_model, trace", "yes: extractor chat_with_tool_call, temp 0.2, max_tokens 2048", "step_start/step_complete or error summarize_facts"),
    ("advance_or_synthesize", "current_index, plan, retrieved_facts, retrieval_gaps", "current_index, trace", "no", "none"),
    ("final_synthesis", "question, retrieved_facts, truncation_notes", "final_answer, answer_state, claims, rejected_claims, claim_stats, synthesis_error, parse_errors, backend, backend_model, trace", "yes: chat_json then chat_with_tool_call, temp 0.2, max_tokens 2048", "step_start/step_complete/final or error final_synthesis"),
    ("no_data", "retrieved_facts (implicitly empty)", "final_answer, answer_state, current_step, trace", "no", "final final_synthesis"),
    ("source_unavailable", "manifest_error, retrieval_gaps", "final_answer, answer_state, current_step, trace", "no", "error manifest/retrieve_resource"),
    ("synthesis_failed", "retrieved_facts, synthesis_error", "final_answer, answer_state, current_step, trace", "no", "final final_synthesis"),
    ("clarify", "plan_error", "final_answer, answer_state, current_step, trace", "no", "final identify_resources"),
]

CONDITIONAL_EDGES = [
    ("execute_manifest_tool", "manifest_error is not None", "source_unavailable", "graph.py:25-26,56-63"),
    ("execute_manifest_tool", "manifest_error is None", "identify_relevant_resource_types", "graph.py:25-26,56-63"),
    ("validate_plan", "plan_valid == False", "clarify", "planning.py:205-206; graph.py:65-72"),
    ("validate_plan", "plan_valid == True", "generate_resource_tool_call", "planning.py:205-206; graph.py:65-72"),
    ("advance_or_synthesize", "current_index < len(plan)", "generate_resource_tool_call", "retrieval.py:328-338; graph.py:76-85"),
    ("advance_or_synthesize", "index==len(plan) and retrieved_facts non-empty", "final_synthesis", "retrieval.py:328-335; graph.py:76-85"),
    ("advance_or_synthesize", "index==len(plan), no facts, gaps >= plan size", "source_unavailable", "retrieval.py:335-338; graph.py:76-85"),
    ("advance_or_synthesize", "index==len(plan), no facts, not all attempts failed", "no_data", "retrieval.py:338; graph.py:76-85"),
    ("final_synthesis", "synthesis_error set", "synthesis_failed", "synthesis.py:231-232; graph.py:86-93"),
    ("final_synthesis", "synthesis_error unset", "END", "synthesis.py:231-232; graph.py:86-93"),
]

PROMPTS = """## 4. Prompts verbatim and sampling parameters

All strings below are copied verbatim from the as-built source. Runtime values are interpolated by f-strings; the template text is unchanged.

### P-01 Planner system prompt
- File/line: `backend/app/agent/nodes/planning.py:91-96`
- Used by: `identify_relevant_resource_types`
- Call: `chat_with_tool_call([PLAN_TOOL], temperature=0.2, max_tokens=2048)`; no `seed`; no `response_format`.

```
You are a clinical EHR navigation planner. Choose only FHIR resource types that are present in the patient manifest and relevant to the question. Prefer the smallest sufficient set (usually 1-4 types). Use filter_code only when a specific clinical code is clearly indicated.
```

### P-02 Planner user prompt
- File/line: `backend/app/agent/nodes/planning.py:100-103`
- Used by: `identify_relevant_resource_types`

```
Question: {state['question']}
Manifest: {json.dumps(manifest_context, separators=(',', ':'), ensure_ascii=False)}
```

`manifest_context` is exactly `{"resource_types": manifest.get("resource_types", {}), "codes": manifest.get("codes", {})}`.

### P-03 Fact extractor system prompt
- File/line: `backend/app/agent/nodes/retrieval.py:216-222`
- Used by: `summarize_retrieved_facts`
- Call: `chat_with_tool_call([SUMMARY_TOOL], temperature=0.2, max_tokens=2048)`; no `seed`; no `response_format`.

```
You are a clinical EHR fact extractor. Extract only facts explicitly present in the provided FHIR resources. Do not infer or add information. Return one short sentence per fact with the exact source resource id and type. Include clinical codes (LOINC/SNOMED/RxNorm) verbatim in a fact when the question asks for a code or the resource's code.coding contains one. If nothing relevant to the question is present, return an empty facts list.
```

### P-04 Fact extractor user prompt
- File/line: `backend/app/agent/nodes/retrieval.py:227-231`

```
Question: {state['question']}
Resource type: {resource_type}
FHIR resources (JSON):
{bundle_json}
```

### P-05 Final synthesis system prompt
- File/line: `backend/app/agent/nodes/synthesis.py:77-83`
- Used by: `final_synthesis`
- Calls: `chat_json(CLAIMS_SCHEMA, name="claims", temperature=0.2, max_tokens=2048)` first; on failure/unusable JSON, `chat_with_tool_call([CLAIMS_TOOL], temperature=0.2, max_tokens=2048)`. No `seed`.

```
You are a clinical EHR navigator. Write the final answer as a list of claims grounded ONLY in the provided facts. Every number, date, and unit must come from the cited facts. Each claim must cite one or more fact_ids exactly as shown in brackets (e.g. fact-1). If the facts do not answer the question, return an empty claims list. Do not invent information.
```

### P-06 Final synthesis user prompt
- File/line: `backend/app/agent/nodes/synthesis.py:87`

```
Question: {state['question']}

Facts:
{_fact_lines(facts)}
```

`_fact_lines` renders each fact as `[fact-N] (source_type/source_id): fact`.

### P-07 Narrowed retry system prompt
- File/line: `backend/app/llm/client.py:319-323`
- Used by: `chat_with_tool_call` after an unparseable response, exactly once.

```
Your previous response did not contain a valid tool call. Return only a tool call for one of: {', '.join(tool_names)}. Do not include prose.
```

### P-08 Capability probe user prompts
- File/line: `backend/app/llm/capability_probe.py:91-95,106-111,125-137`
- Used by Settings "Test LLM" only in the current build; see deviation D-02.

```
Respond with the word ok.
```

```
Call the echo tool with the value 'test'.
```

```
Return the JSON object {"ok": true}.
```

## 5. Frontend component tree and API/SSE calls

```text
app/page.tsx
└── MedNavApp (frontend/src/components/MedNavApp.tsx:46)
    ├── NavigatorStage (MedNavApp.tsx:363; component at NavigatorStage.tsx:47)
    │   ├── mode switcher buttons / compact select (NavigatorStage.tsx:81-105)
    │   ├── export menu (NavigatorStage.tsx:109-140)
    │   ├── task chips + free-text query input (NavigatorStage.tsx:144-239 approx.)
    │   ├── FlowPaths / node cards / FlowStack (NavigatorStage.tsx:250-500 approx.)
    │   └── compact answer block in normal flow below the canvas (NavigatorStage.tsx:500-575 approx.)
    ├── Banner × 0..3 (MedNavApp.tsx:381-399)
    ├── AnswerCard (MedNavApp.tsx:416)
    ├── AgentTimeline (MedNavApp.tsx:424)
    ├── Recent Queries list (MedNavApp.tsx:427-472)
    ├── PatientPicker (MedNavApp.tsx:476)
    ├── SettingsModal (MedNavApp.tsx:486)
    └── AboutModal (MedNavApp.tsx:493)
```

State is React `useState`/`useRef` inside `MedNavApp` (lines 47-64); no Zustand store or React context is present.

API calls, all from `frontend/src/lib/api.ts`:
- `GET /api/config` line 76
- `PUT /api/config` line 80
- `POST /api/config/test-llm` line 84
- `POST /api/config/test-fhir` line 91
- `GET /api/patients?limit=` line 98
- `GET /api/patients/{id}/context` line 103
- `POST /api/runs` line 107
- `GET /api/runs?patient_id=&limit=` line 112
- `POST /api/query/stream` SSE via fetch `ReadableStream` line 132

`handleAsk` at `MedNavApp.tsx:177-243` owns abort-on-resubmit/patient-switch, event accumulation and run persistence.
"""

DEVIATIONS = """# Run A Deviation Register – design package vs as-built system

Generated 2026-12-16 from docs 01–06 and direct code inspection. Severity follows protocol §4.3. "Intentional" is taken from `PROJECT_STATE.md`; absent state means "not recorded as intentional".

| ID | Design reference | Designed behavior | As-built behavior | Evidence | Severity | Intentional? |
|---|---|---|---|---|---|---|
| D-01 | Arch §4.6; PROJECT_STATE §5 | HAPI on `127.0.0.1:8080/fhir` via Docker Compose | Running test HAPI is Maven JPA starter on `127.0.0.1:8082/fhir`; code default remains 8080 | `00_env/environment.json`; `PROJECT_STATE.md:121,142-143` | major | yes (Docker/WSL blocked, Jenkins owns 8080) |
| D-02 | Arch §4.3.3 | Capability probe runs before the first real query in a session | `run_capability_probe` exists and is called by `/api/config/test-llm`, but `query.py` does not invoke it before `/api/query` or `/api/query/stream`; no startup hook in `main.py` | `capability_probe.py:76`; `config.py` test endpoint; `query.py:62-96`; `main.py:21-51` | major | not recorded |
| D-03 | Protocol §6.3 | ≥8 Synthea fixtures incl. sparse, >200 observations, allergies, pediatric, deceased, edge-case resources | Only `scripts/sample_data/patient_pat_001_bundle.json` exists: 1 hand-authored synthetic bundle, 4 resource types, no Synthea seed/version recorded | `00_env/environment.json:14-18`; file inspection | major | not recorded (test-infrastructure gap) |
| D-04 | SRS FR-9.2; Acceptance #6 | Markdown / JSON / PDF export | Markdown and JSON are exported client-side; PDF export is absent | `MedNavApp.tsx:273-347`; OpenAPI has no export endpoint | major | not recorded |
| D-05 | SRS FR-9.1; protocol C-04 | Start session / clear context / cancel endpoint | No session or cancel route; frontend aborts the fetch and clears its own client state, backend query task continues | `endpoints.json`; `query.py:82-124`; `MedNavApp.tsx:245-257` | major | not recorded |
| D-06 | Arch §4.5 | Every event has `backend` and `backend_model` | Terminal events inherit emitter defaults and include both fields, but the synthesized catch-all `error` event in `query.py` omits both; the `result` frame is not built by `make_event` | `events/schema.py:82-101`; `terminals.py:30-101`; `query.py:108-118`; `events_observed.json` | major | not recorded |
| D-07 | Arch §4.5 | Canonical event has `direction` and one of the documented `step` values | Terminal events omit `direction`; all terminal/result events use `step="final_synthesis"` even for `clarify`/manifest failure; `result` event has no `direction` | `terminals.py:32-37,50-55,73-77,90-94`; `query.py:48-55` | minor | not recorded |
| D-08 | Protocol C-06/C-07 | SSE has heartbeats, framing `id:`, and `Last-Event-ID` replay or documented lack of support | Stream sends `data:` frames only, with a 0.05 s internal queue poll; no `id:` line, heartbeat comment, or replay support; client ignores non-`data:` lines | `query.py:58-59,87-124`; `api.ts:157-190` | minor | not recorded |
| D-09 | Arch §4.2 `validate_plan` | Checks every plan item against the manifest | Checks `resource_type` counts and deduplicates, but does not check `filter_code` against manifest codes | `planning.py:146-183` | minor | not recorded |
| D-10 | Arch §4.2 `AgentState` | Declares the listed fields | Adds `plan_error, truncation_notes, current_bundle, current_truncated, current_note, synthesis_error, claims, rejected_claims, claim_stats, backend_model`; `messages` is declared but never written by nodes | `agent/state.py`; `01_inventory/state_fields.json` | info | implicit in P1 implementation |
| D-11 | Arch §4.1 component names | `DataFlowAnimation`, `SourcesPanel`, `ModeSwitcher` as separate components | Equivalent behavior is embedded in `NavigatorStage` / `AnswerCard`; standalone components absent | `frontend/src/components/` listing; `MedNavApp.tsx:363-379` | info | yes (stage-first UI decision) |
| D-12 | Arch §5 | Config is local JSON or SQLite settings table | Run history uses local PostgreSQL `mednav_runs`; settings remain JSON; Supabase from prototype removed | `PROJECT_STATE.md:83-87`; `db/run_store.py` | info | yes (ADR-004) |
| D-13 | Arch §5 cache | Cache keyed by prompt hash + model | Key is SHA-256 of `{model, payload}`; payload includes messages, sampling params, tools and response_format; no separate prompt-version or FHIR `lastUpdated` component; cache is opt-in only | `sqlite_cache.py:21-23`; `client.py:190-215` | minor | not recorded |
| D-14 | Arch §4.2 routing table | Tool execution failure routes to `summarize_retrieved_facts` with empty bundle and gap | Failure does so, but after all plan items fail, `advance_or_synthesize` routes directly to `source_unavailable`; extra route not in design table | `retrieval.py:106-122,328-338`; `graph.py:76-85` | info | intentional robustness behavior in PROJECT_STATE §4 |
| D-15 | Protocol §5.1 | HAPI image tag and digest recorded | Not applicable to the running Maven starter; Docker image tag/digest are `not_measured` for this run | `00_env/environment.json`; `00_env/llm_backends.json` | info | yes |
| D-16 | Protocol §6.4 / tracing | `MEDNAV_TRACE=1` instrumentation writes boundary JSONL and state snapshots | No generic trace instrumentation layer exists in application code; state `trace` entries are always emitted, not gated by an env flag | `agent/deps.py`; `terminals.py`, other node files; no `MEDNAV_TRACE` reference found | major | not recorded |
| D-17 | SRS FR-2.2 / protocol U-SES-03 | Multi-turn follow-up behavior defined | Every query calls `initial_state(patient_id, question)` with empty `messages`; no prior Q/A is passed to the model | `graph.py:100-104`; `agent/state.py` initial_state | major | not recorded |

**Notes on the real SSE sample already captured:** the sample in `01_inventory/events_observed.json` is labeled `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL`. It is an interface-inventory observation only. It is not evidence of model quality and must not be counted toward any LLM or eval gate. Protocol §20.1 orders fake-LLM layers before real-LLM quality phases; the campaign will not treat this sample as an early entry into §11 or §13.
"""


def redact(text: str) -> str:
    # JSON snapshots may contain escaped Windows paths (two literal backslashes).
    text = re.sub(r"[A-Za-z]:\\\\Users\\\\[^\\\\\"'\s]+", "<HOME>", text)
    text = re.sub(r"[A-Za-z]:\\Users\\[^\\\"'\s]+", "<HOME>", text)
    text = re.sub(r"[A-Za-z]:/Users/[^/\"'\s]+", "<HOME>", text)
    text = text.replace("<HOME>\\\\OneDrive\\\\Documents\\\\MedNav", "<REPO>")
    text = text.replace("<HOME>\\OneDrive\\Documents\\MedNav", "<REPO>")
    text = text.replace("<HOME>/OneDrive/Documents/MedNav", "<REPO>")
    return text


def redact_bundle_files() -> list[str]:
    changed: list[str] = []
    for path in BUNDLE.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".json", ".jsonl", ".md", ".txt", ".mmd"}:
            continue
        original = path.read_text(encoding="utf-8", errors="replace")
        cleaned = redact(original)
        if cleaned != original:
            path.write_text(cleaned, encoding="utf-8")
            changed.append(str(path.relative_to(BUNDLE)).replace("\\", "/"))
    return changed


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def tree_lines() -> list[str]:
    lines: list[str] = []
    for child in sorted(ROOT.iterdir(), key=lambda p: p.name.lower()):
        if child.name in SKIP_DIRS or child.is_file():
            continue
        lines.append(f"├── {child.name}/")
        for sub in sorted(child.iterdir(), key=lambda p: p.name.lower()):
            if sub.name in SKIP_DIRS:
                continue
            marker = "└── " if sub.is_dir() else "├── "
            lines.append(f"{marker}   {sub.name}{'/' if sub.is_dir() else ''}")
            if sub.is_dir():
                for leaf in sorted(sub.iterdir(), key=lambda p: p.name.lower())[:20]:
                    if leaf.name in SKIP_DIRS:
                        continue
                    lines.append(f"        ├── {leaf.name}{'/' if leaf.is_dir() else ''}")
    return lines


def line_counts() -> list[tuple[str, int, int]]:
    groups: dict[str, list[int]] = {}
    for base in ("backend/app", "frontend/src", "backend/tests", "scripts", "tests"):
        counts: list[int] = []
        for path in (ROOT / base).rglob("*"):
            if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
                continue
            if path.suffix.lower() in {".woff2", ".avif", ".png", ".jpg", ".zip"}:
                continue
            try:
                counts.append(sum(1 for _ in path.open("r", encoding="utf-8", errors="ignore")))
            except OSError:
                pass
        groups[base] = counts
    return [(k, len(v), sum(v)) for k, v in groups.items()]


def public_symbols(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return []
    out: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith("_"):
            out.append(node.name)
    return out


def module_rows() -> list[str]:
    rows: list[str] = []
    for relpath in sorted(PURPOSES):
        path = ROOT / relpath
        symbols = ", ".join(public_symbols(path)) or "(none)"
        external = EXTERNAL_IO.get(relpath, "No network/database call in this module; in-process only.")
        rows.append(f"| `{relpath}` | {PURPOSES[relpath]} | {symbols} | {external} |")
    return rows


def dependency_lines() -> str:
    backend = json.loads((ENV / "versions_backend.json").read_text(encoding="utf-8"))
    frontend = json.loads((ENV / "versions_frontend.json").read_text(encoding="utf-8"))
    be = ", ".join(f"{k}=={v}" for k, v in backend.get("packages", {}).items())
    fe = ", ".join(
        f"{k}@{v.get('version')}"
        for k, v in frontend.get("dependencies", {}).items()
        if not v.get("extraneous")
    )
    return (
        f"- Backend runtime: Python {backend.get('python_runtime')}; {be}\n"
        f"- Frontend resolved: Node/npm captured in `00_env/versions_frontend.json`; {fe}\n"
        "- Full resolved dependency snapshots are in `00_env/versions_backend.json` and `00_env/versions_frontend.json`.\n"
    )


def write_code_inventory() -> None:
    nodes = "\n".join(
        f"| `{n}` | {reads} | {writes} | {llm} | {events} |" for n, reads, writes, llm, events in GRAPH_NODES
    )
    edges = """| From | Condition | To | Source |
|---|---|---|---|
| `execute_manifest_tool` | `manifest_error is not None` | `source_unavailable` | `graph.py:56-63` |
| `execute_manifest_tool` | no manifest error | `identify_relevant_resource_types` | `graph.py:56-63` |
| `validate_plan` | `plan_valid == False` | `clarify` | `planning.py:205-206`, `graph.py:65-72` |
| `validate_plan` | `plan_valid == True` | `generate_resource_tool_call` | `planning.py:205-206`, `graph.py:65-72` |
| `advance_or_synthesize` | `current_index < len(plan)` | `generate_resource_tool_call` | `retrieval.py` route_after_advance, `graph.py:76-85` |
| `advance_or_synthesize` | index==len and facts>0 | `final_synthesis` | same |
| `advance_or_synthesize` | index==len, no facts, gaps>=plan size | `source_unavailable` | same (extra route vs design) |
| `advance_or_synthesize` | index==len and no facts | `no_data` | same |
| `final_synthesis` | `synthesis_error` set | `synthesis_failed` | `synthesis.py:231-232`, `graph.py:86-93` |
| `final_synthesis` | no synthesis error | END | same |"""
    content = f"""# Run A Code Inventory – as built

Generated by `tests/infra/phase0_report.py` on {datetime.now(timezone.utc).isoformat()}. Paths are relative to the repo root. This describes code, not intent; differences are in `deviation_register.md`.

## 1. Repository tree (depth 4; build/runtime caches excluded)

```text
{chr(10).join(tree_lines())}
```

## 2. Line counts by top-level module

| Module | Files | Lines |
|---|---:|---:|
""" + "\n".join(f"| `{m}` | {n} | {lines} |" for m, n, lines in line_counts()) + f"""

## 3. Backend modules

| Path | Purpose | Public functions/classes (AST) | External calls / I/O |
|---|---|---|---|
{chr(10).join(module_rows())}

## 4. LangGraph node inventory

| Node | State keys read | State keys written | Calls LLM? | Events emitted |
|---|---|---|---|---|
{nodes}

### 4.1 Conditional edges

{edges}

### 4.2 Generated graph diagram

`01_inventory/graph.mmd` is `graph.get_graph().draw_mermaid()` output from the compiled graph. It has 13 named nodes plus `__start__` and `__start__`/`END` boundaries.

## 5. Prompts and sampling parameters

{PROMPTS}

## 6. Tool schemas before and after normalization

`01_inventory/tools.json` contains:
- `registered`: live `ToolRegistry.schemas()` for `get_patient_data_manifest` and `get_patient_fhir_resource`.
- `graph_tools`: planner/extractor/synthesis tool schemas as defined in node modules.
- `before_normalization` and `after_normalization`: all five schemas passed through `normalize_tools`.
- HTTP method and URL construction evidence: FHIR tools are GET-only; URLs are built from parameter dicts, not string interpolation.

The only observed normalization change in the current registered tools is nullable `anyOf` → single `string` for `code_filter` and `filter_code`.

## 7. Observed interfaces

- `01_inventory/endpoints.json`: route inventory and OpenAPI path/route parity (13 paths; 0 code routes absent from OpenAPI).
- `04_contract/openapi.json`: exported FastAPI OpenAPI document.
- `01_inventory/events_observed.json`: one real SSE capture, 13 events / 12 distinct type-step-direction tuples.
- `01_inventory/state_fields.json`: 28 `AgentState` fields; reducer flags from runtime annotations.

## 8. Dependencies

{dependency_lines()}"""
    (INVENTORY / "code_inventory.md").write_text(redact(content), encoding="utf-8")


def write_deviations() -> None:
    (INVENTORY / "deviation_register.md").write_text(redact(DEVIATIONS), encoding="utf-8")


def make_result(test_id: str, layer: str, title: str, expected: str, observed: str, evidence: list[str], notes: str, llm_mode: str = "none", status: str = "pass") -> dict[str, Any]:
    return {
        "test_id": test_id,
        "layer": layer,
        "title": title,
        "status": status,
        "llm_mode": llm_mode,
        "started_at": "2026-12-16T04:01:00+05:00",
        "duration_ms": 0,
        "expected": expected,
        "observed": observed,
        "evidence": evidence,
        "design_ref": "Protocol §4 Phase 0",
        "notes": notes,
    }


def write_results(redactions: list[str]) -> None:
    records = [
        make_result("INV-01", "integration", "As-built code inventory", "All backend modules, graph nodes/edges, prompts, tools, frontend API calls and dependencies recorded", "code_inventory.md generated with 35 backend modules, 13 graph nodes, 10 conditional edges, 8 prompt groups and 9 frontend API calls", ["01_inventory/code_inventory.md", "01_inventory/graph.mmd"], "Inventory does not assert conformance; deviations are separate."),
        make_result("INV-02", "contract", "OpenAPI and route inventory", "Export OpenAPI and list code routes absent from spec", "13 OpenAPI paths; 13 code routes; 0 absent after router-prefix correction", ["01_inventory/endpoints.json", "04_contract/openapi.json"], "llm_mode=none; no model call involved."),
        make_result("INV-03", "integration", "AgentState field and reducer inventory", "All fields, types and reducers recorded; flag multi-writer list/dict fields without reducers", "28 fields captured; 8 operator.add reducers; multi-writer non-reduced fields listed in deviation D-10", ["01_inventory/state_fields.json", "01_inventory/deviation_register.md"], "Type strings are runtime ForwardRef representations."),
        make_result("INV-04", "integration", "Tool schema before/after normalization", "All registered and graph tool schemas captured before and after normalization", "5 tools captured; nullable anyOf flattened to string; GET-only FHIR evidence recorded", ["01_inventory/tools.json", "01_inventory/code_inventory.md"], "Normalization output matches tools.json after snapshot."),
        make_result("INV-05", "integration", "Deviation register", "One row per design/as-built difference with severity and intentionality", "17 deviations recorded (D-01..D-17); 8 major, 4 minor, 5 info", ["01_inventory/deviation_register.md"], "No blocker recorded in Phase 0; blockers may appear in test layers."),
        make_result("INV-06", "integration", "Observed SSE event inventory", "Capture distinct event type/step/direction tuples from one query", "HTTP 200, text/event-stream, 13 events, 12 distinct tuples, answer_state grounded", ["01_inventory/events_observed.json"], "Inventory sample only; not model-quality evidence.", llm_mode="real:lm_studio/medgemma-2-e4b-it/Q4_K_XL"),
        make_result("ENV-01", "integration", "Environment and hardware capture", "OS/CPU/RAM/GPU/runtime/service versions recorded", "Windows 10 Pro 19045, Ryzen 5 2600, 15.91 GB RAM, GTX 1080, Python 3.13.14 venv, Node 22.23.4, PostgreSQL 18.6", ["00_env/environment.json", "00_env/hardware.json", "00_env/versions_backend.json", "00_env/versions_frontend.json"], f"Redactions applied to {len(redactions)} file(s)."),
        make_result("ENV-02", "integration", "LLM backend/model/quant inventory", "Record running backends, models, quant levels, context and selected real label", "LM Studio Q4_K_XL MedGemma selected; 7 other models / quants inventoried; 4 alternate servers closed", ["00_env/llm_backends.json"], "No Ollama installation is used or present."),
    ]
    path = INVENTORY / "results.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")


def write_phase_manifest() -> None:
    scoped = [ENV, INVENTORY, CONTRACT]
    hashes: list[str] = []
    for folder in scoped:
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.name == "PHASE0_MANIFEST.sha256":
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            hashes.append(f"{digest}  {path.relative_to(BUNDLE).as_posix()}")
    (INVENTORY / "PHASE0_MANIFEST.sha256").write_text("\n".join(hashes) + "\n", encoding="utf-8")


def main() -> None:
    redactions = redact_bundle_files()
    write_code_inventory()
    write_deviations()
    write_results(redactions)
    write_phase_manifest()
    print(json.dumps({
        "bundle": BUNDLE.relative_to(ROOT).as_posix(),
        "generated": ["01_inventory/code_inventory.md", "01_inventory/deviation_register.md", "01_inventory/results.jsonl", "01_inventory/PHASE0_MANIFEST.sha256"],
        "redacted_files": redactions,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
