export type Mode = "clinical" | "education" | "debug";

export type AnswerState =
  | "pending"
  | "grounded"
  | "no_data"
  | "source_unavailable"
  | "synthesis_failed";

export interface PatientSummary {
  id: string;
  mrn: string | null;
  name: string;
  gender: string | null;
  birth_date: string | null;
  age: number | null;
}

export interface EncounterItem {
  date: string;
  type: string;
  note: string;
}

export interface VitalItem {
  label: string;
  value: string;
  trend?: string;
}

export interface PatientContext {
  id: string;
  mrn: string;
  name: string;
  age: number | null;
  sex: string;
  gender: string | null;
  birth_date: string | null;
  conditions: string[];
  allergies: string[];
  medications: string[];
  lastEncounters: EncounterItem[];
  vitals: VitalItem[];
  resource_types: Record<string, number>;
}

export interface SourceItem {
  resource_type: string;
  resource_id: string;
  label?: string;
}

export interface Claim {
  text: string;
  fact_ids: string[];
  /** Code-computed facts (calc-N) the claim used: ages, counts, changes. */
  derived_ids?: string[];
}

/** A fact computed by code from the record (age, series, count). */
export interface DerivedFact {
  id: string;
  kind: string;
  text: string;
  fact_ids: string[];
}

/** Who wrote the final answer: MedGemma (verified) or code as the fallback. */
export type AnswerSource = "model" | "code_fallback";

export interface RejectedClaim {
  text: string;
  fact_ids: string[];
  reasons?: string[];
}

export interface ClaimStats {
  pre_verifier?: number;
  post_verifier?: number;
  rejected?: number;
}

export type EventType = "step_start" | "step_complete" | "flow" | "final" | "error" | "result";

export type EventDirection = "fhir_to_model" | "model_to_fhir" | "model_to_answer";

export interface AgentEvent {
  type: EventType;
  event_id?: string;
  timestamp?: string;
  step?: string;
  direction?: EventDirection | null;
  backend?: string;
  backend_model?: string;
  summary?: string;
  data?: Record<string, unknown>;
}

export interface ResultPayload {
  type?: "result";
  event_id?: string;
  timestamp?: string;
  answer_state: AnswerState;
  final_answer: string | null;
  claims: Claim[];
  rejected_claims: RejectedClaim[];
  claim_stats: ClaimStats;
  sources: SourceItem[];
  retrieval_gaps: string[];
  parse_errors: string[];
  truncation_notes: string[];
  raw_resource_ids: string[];
  backend: string;
  backend_model: string;
  trace: Record<string, unknown>[];
  answer_source?: AnswerSource | null;
  derived_facts?: DerivedFact[];
  draft_answer?: string | null;
}

export type StepKind = "manifest" | "plan" | "fetch" | "summarize" | "synthesis";

export interface TraceStep {
  id: string;
  kind: StepKind;
  status: "active" | "done";
  label: string;
  detail: string;
  intermediateSummary?: string;
  raw?: string;
}

export type FlowEdge = "fhir-to-model" | "model-to-fhir" | "model-to-answer" | null;

export type RunStatus = "idle" | "running" | "complete" | "error";

export interface RunView {
  id: string;
  query: string;
  status: RunStatus;
  events: AgentEvent[];
  steps: TraceStep[];
  result: ResultPayload | null;
  error: string | null;
  startedAt: string;
  completedAt?: string;
  latencyMs?: number;
}

export interface LLMSettingsPublic {
  base_url: string;
  model: string;
  temperature: number;
  max_tokens: number;
  api_key_set: boolean;
}

export interface ProviderPreset {
  id: string;
  label: string;
  base_url: string;
  requires_api_key: boolean;
  example_model: string;
}

export interface ConfigPublic {
  llm: LLMSettingsPublic;
  fhir_base_url: string;
  allow_external_endpoints: boolean;
  show_external_endpoint_banner: boolean;
  presets: ProviderPreset[];
}

export interface CapabilityReport {
  api_reachable: boolean;
  tools_supported_structured: boolean;
  tools_supported_text_fallback: boolean;
  json_schema_supported: boolean;
  backend: string;
  backend_model: string;
  errors: string[];
  latency_ms: number;
  tool_calling_supported: boolean;
  supported: boolean;
}

export interface FHIRHealth {
  reachable: boolean;
  status: string;
  fhir_version: string | null;
  software: string | null;
  error: string | null;
  latency_ms: number;
}

export interface RunRecord {
  id: string;
  run_id: string;
  patient_id: string;
  query: string;
  mode: string | null;
  status: string;
  answer_state: AnswerState | null;
  steps: TraceStep[];
  events: AgentEvent[];
  result: ResultPayload | null;
  error: string | null;
  started_at: string;
  completed_at: string | null;
  total_latency_ms: number | null;
  backend: string | null;
  backend_model: string | null;
}

export interface RunCreatePayload {
  run_id: string;
  patient_id: string;
  query: string;
  mode: Mode;
  status: string;
  answer_state: AnswerState | null;
  steps: TraceStep[];
  events: AgentEvent[];
  result: ResultPayload | null;
  error: string | null;
  started_at: string;
  completed_at?: string | null;
  total_latency_ms?: number | null;
  backend?: string | null;
  backend_model?: string | null;
}
