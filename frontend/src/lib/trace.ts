import type {
  AgentEvent,
  AnswerState,
  EventDirection,
  FlowEdge,
  PatientContext,
  RunRecord,
  RunView,
  StepKind,
  TraceStep,
} from "@/types/mednav";

const STEP_KIND: Record<string, StepKind> = {
  manifest: "manifest",
  identify_resources: "plan",
  retrieve_resource: "fetch",
  summarize_facts: "summarize",
  final_synthesis: "synthesis",
};

const STEP_LABEL: Record<string, string> = {
  manifest: "Patient manifest",
  identify_resources: "Plan resources",
  retrieve_resource: "Retrieve resources",
  summarize_facts: "Extract clinical facts",
  final_synthesis: "Synthesize answer",
};

function summarizeData(data?: Record<string, unknown>): string | undefined {
  if (!data) return undefined;
  const parts: string[] = [];
  if (Array.isArray(data.plan) && data.plan.length > 0) {
    const items = data.plan
      .map((item) => {
        if (typeof item !== "object" || item === null) return null;
        const p = item as { resource_type?: string; filter_code?: string | null };
        return p.resource_type
          ? `${p.resource_type}${p.filter_code ? ` (${p.filter_code})` : ""}`
          : null;
      })
      .filter(Boolean);
    if (items.length) parts.push(`Plan: ${items.join(", ")}`);
  }
  if (typeof data.plan_error === "string" && data.plan_error) parts.push(data.plan_error);
  if (typeof data.shown === "number" && typeof data.total === "number") {
    parts.push(`Shown ${data.shown} of ${data.total}${data.truncated ? " (truncated)" : ""}`);
  }
  if (typeof data.fact_count === "number") parts.push(`${data.fact_count} fact(s)`);
  if (typeof data.answer_state === "string") parts.push(`state: ${data.answer_state}`);
  if (typeof data.claim_stats === "object" && data.claim_stats !== null) {
    const stats = data.claim_stats as { pre_verifier?: number; post_verifier?: number; rejected?: number };
    parts.push(
      `claims verified ${stats.post_verifier ?? 0}/${stats.pre_verifier ?? 0}` +
        (stats.rejected ? `, rejected ${stats.rejected}` : ""),
    );
  }
  if (typeof data.error === "string" && data.error) parts.push(data.error);
  if (parts.length === 0) {
    const raw = JSON.stringify(data);
    if (raw && raw !== "{}") parts.push(raw.length > 220 ? `${raw.slice(0, 220)}…` : raw);
  }
  return parts.join(" · ") || undefined;
}

/** Build timeline steps from the canonical backend SSE event stream. */
export function deriveTraceSteps(events: AgentEvent[]): TraceStep[] {
  const steps: TraceStep[] = [];
  let counter = 0;

  for (const event of events) {
    if (event.type === "result" || event.type === "flow") continue;
    const kind = STEP_KIND[event.step ?? ""] ?? "synthesis";
    const label = STEP_LABEL[event.step ?? ""] ?? event.step ?? "Step";
    const raw = event.data ? JSON.stringify(event.data, null, 2) : undefined;

    if (event.type === "step_start") {
      steps.push({
        id: `step-${counter++}`,
        kind,
        status: "active",
        label,
        detail: event.summary ?? "",
        raw,
      });
      continue;
    }

    if (event.type === "step_complete") {
      const active = [...steps].reverse().find((s) => s.kind === kind && s.status === "active");
      if (active) {
        active.status = "done";
        active.detail = event.summary ?? active.detail;
        active.intermediateSummary = summarizeData(event.data);
        active.raw = raw ?? active.raw;
      } else {
        steps.push({
          id: `step-${counter++}`,
          kind,
          status: "done",
          label,
          detail: event.summary ?? "",
          intermediateSummary: summarizeData(event.data),
          raw,
        });
      }
      continue;
    }

    if (event.type === "error") {
      const active = [...steps].reverse().find((s) => s.kind === kind && s.status === "active");
      const detail = event.summary ?? "Step failed";
      const intermediate = summarizeData(event.data);
      if (active) {
        active.status = "done";
        active.detail = detail;
        active.intermediateSummary = intermediate;
        active.raw = raw ?? active.raw;
      } else {
        steps.push({
          id: `step-${counter++}`,
          kind,
          status: "done",
          label: `${label} (error)`,
          detail,
          intermediateSummary: intermediate,
          raw,
        });
      }
      continue;
    }

    if (event.type === "final") {
      steps.push({
        id: `step-${counter++}`,
        kind,
        status: "done",
        label: event.step === "identify_resources" ? "Clarification requested" : "Final response",
        detail: event.summary ?? "",
        intermediateSummary: summarizeData(event.data),
        raw,
      });
    }
  }

  return steps;
}

export function stepKindFromStep(step: string | undefined): StepKind {
  return STEP_KIND[step ?? ""] ?? "synthesis";
}

/** Kind of the step currently in flight (for the stage flow caption). */
export function deriveActiveKind(events: AgentEvent[]): StepKind | null {
  let active: StepKind | null = null;
  for (const event of events) {
    if (event.type === "result" || event.type === "flow") continue;
    const kind = stepKindFromStep(event.step);
    if (event.type === "step_start") {
      active = kind;
    } else if (event.type === "step_complete") {
      if (active === kind) active = null;
    } else if (event.type === "error" || event.type === "final") {
      active = null;
    }
  }
  return active;
}

export function runRecordToView(record: RunRecord): RunView {
  const events = record.events ?? [];
  const steps =
    record.steps && record.steps.length > 0 ? record.steps : deriveTraceSteps(events);
  return {
    id: record.run_id,
    query: record.query,
    status: record.status === "error" ? "error" : "complete",
    events,
    steps,
    result: record.result,
    error: record.error,
    startedAt: record.started_at,
    completedAt: record.completed_at ?? undefined,
    latencyMs: record.total_latency_ms ?? undefined,
  };
}

export function directionToEdge(direction: EventDirection | null | undefined): FlowEdge {
  if (direction === "fhir_to_model") return "fhir-to-model";
  if (direction === "model_to_fhir") return "model-to-fhir";
  if (direction === "model_to_answer") return "model-to-answer";
  return null;
}

/** Current data-flow edge derived from the most recent directional event. */
export function deriveFlowEdge(events: AgentEvent[]): FlowEdge {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const event = events[i];
    if (event.type === "result" || event.type === "flow") continue;
    const edge = directionToEdge(event.direction);
    if (edge) return edge;
    if (event.type === "step_complete" || event.type === "final") return null;
  }
  return null;
}

export const ANSWER_STATE_LABEL: Record<AnswerState, string> = {
  grounded: "Grounded",
  no_data: "No data",
  source_unavailable: "Source unavailable",
  synthesis_failed: "Synthesis unavailable",
  pending: "Clarification needed",
};

export function suggestedQuestions(patient: PatientContext | null): string[] {
  if (!patient) return [];
  const questions: string[] = [];
  if (patient.conditions.length > 0) {
    questions.push(`What is the current management of ${patient.conditions[0]}?`);
  } else {
    questions.push("Summarize this patient's active conditions and medications.");
  }
  questions.push("What were the latest laboratory results and their dates?");
  if (patient.lastEncounters.length > 0) {
    questions.push("Summarize the most recent encounters.");
  } else {
    questions.push("What medications is this patient taking?");
  }
  return questions;
}


/** The code answer streamed before MedGemma's final answer (hybrid H1), if any. */
export function deriveDraftAnswer(events: AgentEvent[]): string | null {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const draft = events[i].type === "flow" ? events[i].data?.draft_answer : undefined;
    if (typeof draft === "string" && draft.trim()) return draft;
  }
  return null;
}

/** One-line attribution for the final answer. */
export function answerSourceLabel(source: string | null | undefined): string | null {
  if (source === "model") return "Written by MedGemma · every value checked against the record";
  if (source === "code_fallback") return "Read from the record by code";
  return null;
}
