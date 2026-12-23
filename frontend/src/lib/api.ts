import type {
  AgentEvent,
  CapabilityReport,
  ConfigPublic,
  FHIRHealth,
  PatientContext,
  PatientSummary,
  ResultPayload,
  RunCreatePayload,
  RunRecord,
} from "@/types/mednav";

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function parseError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.detail === "string") return body.detail;
    if (Array.isArray(body?.detail)) {
      return body.detail.map((d: { msg?: string }) => d?.msg ?? JSON.stringify(d)).join("; ");
    }
    return JSON.stringify(body);
  } catch {
    return (await response.text().catch(() => "")) || response.statusText;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
      cache: "no-store",
    });
  } catch (err) {
    throw new ApiError(
      0,
      `Backend unreachable at ${API_BASE}. Is the FastAPI server running? (${err instanceof Error ? err.message : "network error"})`,
    );
  }
  if (!response.ok) {
    throw new ApiError(response.status, await parseError(response));
  }
  return (await response.json()) as T;
}

export interface LLMUpdate {
  base_url?: string;
  api_key?: string;
  model?: string;
  temperature?: number;
  max_tokens?: number;
}

export interface ConfigUpdate {
  llm?: LLMUpdate;
  fhir_base_url?: string;
  allow_external_endpoints?: boolean;
}

export function fetchConfig(): Promise<ConfigPublic> {
  return request<ConfigPublic>("/api/config");
}

export function updateConfig(update: ConfigUpdate): Promise<ConfigPublic> {
  return request<ConfigPublic>("/api/config", { method: "PUT", body: JSON.stringify(update) });
}

export function testLlm(update?: LLMUpdate): Promise<CapabilityReport> {
  return request<CapabilityReport>("/api/config/test-llm", {
    method: "POST",
    body: JSON.stringify(update ?? null),
  });
}

export function testFhir(fhirBaseUrl?: string): Promise<FHIRHealth> {
  return request<FHIRHealth>("/api/config/test-fhir", {
    method: "POST",
    body: JSON.stringify(fhirBaseUrl ? { fhir_base_url: fhirBaseUrl } : {}),
  });
}

export async function fetchPatients(limit = 20): Promise<PatientSummary[]> {
  const data = await request<{ patients: PatientSummary[] }>(`/api/patients?limit=${limit}`);
  return data.patients;
}

export function fetchPatientContext(patientId: string): Promise<PatientContext> {
  return request<PatientContext>(`/api/patients/${encodeURIComponent(patientId)}/context`);
}

export function saveRun(payload: RunCreatePayload): Promise<RunRecord> {
  return request<RunRecord>("/api/runs", { method: "POST", body: JSON.stringify(payload) });
}

export async function fetchRuns(patientId: string, limit = 5): Promise<RunRecord[]> {
  const data = await request<{ runs: RunRecord[] }>(
    `/api/runs?patient_id=${encodeURIComponent(patientId)}&limit=${limit}`,
  );
  return data.runs;
}

export interface StreamQueryParams {
  patientId: string;
  question: string;
  signal?: AbortSignal;
  onEvent: (event: AgentEvent) => void;
}

export async function runQueryStream({
  patientId,
  question,
  signal,
  onEvent,
}: StreamQueryParams): Promise<ResultPayload> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/query/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ patient_id: patientId, question }),
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(
      0,
      `Backend unreachable at ${API_BASE}. Is the FastAPI server running? (${err instanceof Error ? err.message : "network error"})`,
    );
  }
  if (!response.ok) {
    throw new ApiError(response.status, await parseError(response));
  }
  if (!response.body) {
    throw new Error("Streaming response body is unavailable in this browser.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: ResultPayload | null = null;

  const handleChunk = (chunk: string) => {
    const dataLines = chunk
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart());
    if (dataLines.length === 0) return;
    const payloadText = dataLines.join("\n");
    try {
      const event = JSON.parse(payloadText) as AgentEvent;
      onEvent(event);
      if (event.type === "result") {
        result = event as unknown as ResultPayload;
      }
    } catch {
      // Ignore keep-alive or malformed frames; the stream continues.
    }
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        handleChunk(buffer.slice(0, boundary));
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf("\n\n");
      }
    }
    if (buffer.trim()) handleChunk(buffer);
  } finally {
    reader.releaseLock();
  }

  if (!result) {
    throw new Error("The agent stream ended without a final result.");
  }
  return result;
}
