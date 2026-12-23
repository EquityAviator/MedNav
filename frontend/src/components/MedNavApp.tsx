"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { X } from "lucide-react";
import { AgentTimeline } from "@/components/AgentTimeline";
import { AnswerCard } from "@/components/AnswerCard";
import { NavigatorStage } from "@/components/NavigatorStage";
import { PatientPicker } from "@/components/PatientPicker";
import { SettingsModal } from "@/components/SettingsModal";
import {
  fetchConfig,
  fetchPatientContext,
  fetchPatients,
  fetchRuns,
  runQueryStream,
  saveRun,
} from "@/lib/api";
import {
  ANSWER_STATE_LABEL,
  deriveTraceSteps,
  runRecordToView,
  suggestedQuestions,
} from "@/lib/trace";
import type {
  AgentEvent,
  ConfigPublic,
  Mode,
  PatientContext,
  PatientSummary,
  RunCreatePayload,
  RunRecord,
  RunView,
} from "@/types/mednav";

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : "Request failed";
}

function formatWhen(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function MedNavApp() {
  const [config, setConfig] = useState<ConfigPublic | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [patientsLoading, setPatientsLoading] = useState(true);
  const [patientsError, setPatientsError] = useState<string | null>(null);
  const [patientId, setPatientId] = useState<string | null>(null);
  const [patientCtx, setPatientCtx] = useState<PatientContext | null>(null);
  const [patientError, setPatientError] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("clinical");
  const [run, setRun] = useState<RunView | null>(null);
  const [recentRuns, setRecentRuns] = useState<RunRecord[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const eventsRef = useRef<AgentEvent[]>([]);
  const detailsRef = useRef<HTMLDivElement | null>(null);

  const loadConfig = useCallback(async () => {
    try {
      const cfg = await fetchConfig();
      setConfig(cfg);
      setConfigError(null);
    } catch (err) {
      setConfigError(errorMessage(err));
    }
  }, []);

  const loadPatients = useCallback(async () => {
    setPatientsLoading(true);
    setPatientsError(null);
    try {
      const list = await fetchPatients();
      setPatients(list);
      if (list.length > 0) {
        setPatientId((prev) => prev ?? list[0].id);
      }
    } catch (err) {
      setPatientsError(errorMessage(err));
    } finally {
      setPatientsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadConfig();
    void loadPatients();
    return () => {
      abortRef.current?.abort();
    };
  }, [loadConfig, loadPatients]);

  useEffect(() => {
    if (!patientId) {
      setPatientCtx(null);
      setPatientError(null);
      setRecentRuns([]);
      return;
    }
    let stale = false;
    fetchPatientContext(patientId)
      .then((ctx) => {
        if (!stale) {
          setPatientCtx(ctx);
          setPatientError(null);
        }
      })
      .catch((err) => {
        if (!stale) {
          setPatientCtx(null);
          setPatientError(errorMessage(err));
        }
      });
    return () => {
      stale = true;
    };
  }, [patientId, config?.fhir_base_url]);

  // Load recent runs for the selected patient; restore the latest run (PostgreSQL).
  useEffect(() => {
    if (!patientId) return;
    let stale = false;
    fetchRuns(patientId, 5)
      .then((records) => {
        if (stale) return;
        setRecentRuns(records);
        if (records.length > 0) {
          setRun(runRecordToView(records[0]));
        }
      })
      .catch(() => {
        if (!stale) setRecentRuns([]);
      });
    return () => {
      stale = true;
    };
  }, [patientId]);

  const persistRun = useCallback(
    (finished: RunView, pid: string, runMode: Mode) => {
      if (!finished.result) return;
      const payload: RunCreatePayload = {
        run_id: finished.id,
        patient_id: pid,
        query: finished.query,
        mode: runMode,
        status: finished.status,
        answer_state: finished.result.answer_state,
        steps: finished.steps,
        events: finished.events,
        result: finished.result,
        error: finished.error,
        started_at: finished.startedAt,
        completed_at: finished.completedAt ?? null,
        total_latency_ms: finished.latencyMs ?? null,
        backend: finished.result.backend ?? null,
        backend_model: finished.result.backend_model ?? null,
      };
      saveRun(payload)
        .then((record) => {
          setRecentRuns((prev) => [record, ...prev.filter((r) => r.run_id !== record.run_id)].slice(0, 5));
        })
        .catch(() => {
          // History is optional; a DB outage never breaks the query result.
        });
    },
    [],
  );

  const handleAsk = useCallback(
    async (question: string) => {
      if (!patientId) return;
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      eventsRef.current = [];
      const started = performance.now();
      const runId = `run-${Date.now()}`;
      const startedAt = new Date().toISOString();
      setRun({
        id: runId,
        query: question,
        status: "running",
        events: [],
        steps: [],
        result: null,
        error: null,
        startedAt,
      });

      const finalize = (status: RunView["status"], result: RunView["result"], error: string | null) => {
        const events = eventsRef.current;
        const finished: RunView = {
          id: runId,
          query: question,
          status,
          events,
          steps: deriveTraceSteps(events),
          result,
          error,
          startedAt,
          completedAt: new Date().toISOString(),
          latencyMs: Math.round(performance.now() - started),
        };
        setRun(finished);
        persistRun(finished, patientId, mode);
      };

      try {
        const result = await runQueryStream({
          patientId,
          question,
          signal: controller.signal,
          onEvent: (event) => {
            eventsRef.current = [...eventsRef.current, event];
            setRun((prev) => {
              if (!prev) return prev;
              const events = eventsRef.current;
              return { ...prev, events, steps: deriveTraceSteps(events) };
            });
          },
        });
        const status: RunView["status"] =
          result.answer_state === "source_unavailable" || result.answer_state === "synthesis_failed"
            ? "error"
            : "complete";
        finalize(status, result, null);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        finalize("error", null, errorMessage(err));
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }
    },
    [mode, patientId, persistRun],
  );

  const handleSelectPatient = useCallback(
    (id: string) => {
      setPickerOpen(false);
      if (id === patientId) return;
      abortRef.current?.abort();
      abortRef.current = null;
      setPatientId(id);
      setRun(null);
      setRecentRuns([]);
      setDetailsOpen(false);
    },
    [patientId],
  );

  const handleSavedConfig = useCallback(
    (cfg: ConfigPublic) => {
      setConfig(cfg);
      setConfigError(null);
      void loadPatients();
    },
    [loadPatients],
  );

  const showDetails = useCallback(() => {
    setDetailsOpen(true);
    setTimeout(() => detailsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
  }, []);

  const handleExport = useCallback(() => {
    if (!run || !run.result) return;
    const payload = {
      exportedAt: new Date().toISOString(),
      system: "MedNav – Local EHR Navigator Agent",
      disclaimer: "Synthetic data only. Not for clinical use.",
      patient: patientCtx ? { id: patientCtx.id, mrn: patientCtx.mrn, name: patientCtx.name } : null,
      query: run.query,
      mode,
      runId: run.id,
      status: run.status,
      startedAt: run.startedAt,
      completedAt: run.completedAt,
      latencyMs: run.latencyMs,
      events: run.events,
      steps: run.steps,
      result: run.result,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `mednav-trace-${run.id}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }, [mode, patientCtx, run]);

  const handleExportMarkdown = useCallback(() => {
    if (!run || !run.result) return;
    const result = run.result;
    const lines: string[] = [
      "# MedNav – Clinical Note",
      "",
      `**Patient:** ${patientCtx?.name ?? "Unknown"} (${patientCtx?.mrn ?? patientId ?? "n/a"})`,
      `**Question:** ${run.query}`,
      `**Mode:** ${mode}`,
      `**Answer state:** ${result.answer_state}`,
      `**Generated:** ${new Date().toISOString()}`,
      `**Backend:** ${result.backend}${result.backend_model ? ` / ${result.backend_model}` : ""}`,
      "",
      "## Answer",
      "",
      result.final_answer ?? "",
      "",
    ];
    if (result.claims.length > 0) {
      lines.push("## Verified Claims", "");
      result.claims.forEach((claim) => {
        lines.push(`- ${claim.text}${claim.fact_ids.length ? ` [${claim.fact_ids.join(", ")}]` : ""}`);
      });
      lines.push("");
    }
    if (result.sources.length > 0) {
      lines.push("## Sources", "");
      result.sources.forEach((source) => {
        lines.push(
          `- ${source.resource_type}/${source.resource_id}${
            source.label ? ` — ${source.label}` : ""
          }`,
        );
      });
      lines.push("");
    }
    if (result.truncation_notes.length > 0) {
      lines.push("## Data notes", "", ...result.truncation_notes.map((note) => `- ${note}`), "");
    }
    lines.push("---", "", "Synthetic data only. Research/educational prototype — not medical advice.");
    const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `mednav-note-${run.id}.md`;
    anchor.click();
    URL.revokeObjectURL(url);
  }, [mode, patientCtx, patientId, run]);

  const tasks = useMemo(() => suggestedQuestions(patientCtx), [patientCtx]);
  const detailsVisible = detailsOpen || mode !== "clinical";

  return (
    <div className="min-h-screen">
      {config?.show_external_endpoint_banner && (
        <div
          role="status"
          className="border-b border-caution-500/40 bg-caution-50 px-4 py-2 text-center font-mono text-[11px] uppercase tracking-wider text-caution-700"
        >
          External endpoints enabled — non-loopback traffic is permitted. Patient data may leave this machine.
        </div>
      )}

      <NavigatorStage
        patient={patientCtx}
        run={run}
        mode={mode}
        tasks={tasks}
        onAsk={handleAsk}
        onModeChange={(next) => {
          setMode(next);
          if (next !== "clinical") setDetailsOpen(false);
        }}
        onChangePatient={() => setPickerOpen(true)}
        onOpenSettings={() => setSettingsOpen(true)}
        onExportJson={handleExport}
        onExportMarkdown={handleExportMarkdown}
        onOpenAbout={() => setAboutOpen(true)}
        onShowDetails={showDetails}
      />

      {(configError || patientsError || patientError) && (
        <div className="mx-auto max-w-[1450px] space-y-2 px-4 pb-4 sm:px-6">
          {configError && (
            <Banner
              message={`Configuration unavailable: ${configError}`}
              actionLabel="Retry"
              onAction={() => void loadConfig()}
            />
          )}
          {patientsError && (
            <Banner
              message={`Patient list unavailable: ${patientsError}`}
              actionLabel="Retry"
              onAction={() => void loadPatients()}
            />
          )}
          {patientError && <Banner message={`Patient context unavailable: ${patientError}`} />}
        </div>
      )}

      {detailsVisible && (
        <div ref={detailsRef} className="mx-auto max-w-[1450px] space-y-4 px-4 pb-10 sm:px-6">
          <div className="flex items-center justify-between pt-1">
            <span className="eyebrow">Answer details &amp; trace</span>
            {mode === "clinical" && (
              <button
                onClick={() => setDetailsOpen(false)}
                className="focus-ring rounded-md border border-ink-200 bg-white px-2.5 py-1 font-mono text-[10px] font-medium uppercase tracking-wider text-ink-500 transition-colors hover:border-signal-400 hover:text-signal-700"
              >
                Hide details
              </button>
            )}
          </div>

          {run && (run.result || run.status === "error") ? (
            <AnswerCard run={run} mode={mode} />
          ) : (
            <div className="panel px-5 py-4 text-center font-mono text-[11px] uppercase tracking-[0.14em] text-ink-400">
              {run?.status === "running" ? "Agent is navigating the record…" : "No answer yet — run a task from the stage."}
            </div>
          )}

          {run && run.steps.length > 0 && (
            <AgentTimeline steps={run.steps} mode={mode} running={run.status === "running"} />
          )}

          {recentRuns.length > 0 && (
            <section className="panel overflow-hidden">
              <div className="flex items-center justify-between border-b hairline px-5 py-3">
                <h2 className="eyebrow">Recent Queries</h2>
                <span className="font-mono text-[10.5px] text-ink-400">stored in local PostgreSQL</span>
              </div>
              <ul className="divide-y hairline">
                {recentRuns.map((record) => {
                  const active = run?.id === record.run_id;
                  const state = record.answer_state;
                  return (
                    <li key={record.run_id}>
                      <button
                        onClick={() => {
                          setRun(runRecordToView(record));
                          setTimeout(
                            () => window.scrollTo({ top: 0, behavior: "smooth" }),
                            30,
                          );
                        }}
                        className={`focus-ring flex w-full items-center gap-3 px-5 py-3 text-left transition-colors hover:bg-signal-50/50 ${
                          active ? "bg-signal-50/40" : ""
                        }`}
                      >
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-[13px] font-medium text-ink-800">
                            {record.query}
                          </span>
                          <span className="mt-0.5 block font-mono text-[10.5px] text-ink-400">
                            {formatWhen(record.started_at)}
                            {record.total_latency_ms != null ? ` · ${record.total_latency_ms}ms` : ""}
                            {record.backend ? ` · ${record.backend}` : ""}
                          </span>
                        </span>
                        {state && (
                          <span className="shrink-0 rounded border border-ink-200 bg-white px-1.5 py-0.5 font-mono text-[9.5px] uppercase tracking-wider text-ink-500">
                            {ANSWER_STATE_LABEL[state] ?? state}
                          </span>
                        )}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
        </div>
      )}

      <PatientPicker
        open={pickerOpen}
        patients={patients}
        loading={patientsLoading}
        error={patientsError}
        currentId={patientId}
        onClose={() => setPickerOpen(false)}
        onSelect={handleSelectPatient}
        onRefresh={() => void loadPatients()}
      />
      <SettingsModal
        open={settingsOpen}
        initial={config}
        onClose={() => setSettingsOpen(false)}
        onSaved={handleSavedConfig}
      />

      {aboutOpen && <AboutModal onClose={() => setAboutOpen(false)} />}
    </div>
  );
}

function Banner({
  message,
  actionLabel,
  onAction,
}: {
  message: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex items-start justify-between gap-3 rounded-lg border border-critical-500/30 bg-critical-50 px-4 py-3 text-[12.5px] leading-relaxed text-critical-700"
    >
      <span>{message}</span>
      {actionLabel && onAction && (
        <button
          onClick={onAction}
          className="focus-ring shrink-0 rounded-md border border-ink-200 bg-white px-2.5 py-1 font-mono text-[11px] font-medium text-ink-600 transition-colors hover:text-signal-700"
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}

function AboutModal({ onClose }: { onClose: () => void }) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-ink-950/40 p-4 pt-[10vh] backdrop-blur-sm"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="About MedNav"
    >
      <div
        className="w-full max-w-lg overflow-hidden rounded-2xl border border-ink-200/70 bg-white shadow-lift"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b hairline px-6 py-4">
          <h2 className="font-serif text-lg font-medium tracking-tight text-ink-900">About MedNav</h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="focus-ring rounded-lg p-1.5 text-ink-400 transition-colors hover:bg-ink-100 hover:text-ink-700"
          >
            <X className="h-4 w-4" strokeWidth={1.8} />
          </button>
        </div>
        <div className="space-y-3 px-6 py-5 text-[13px] leading-relaxed text-ink-600">
          <p>
            MedNav is a local, offline-first EHR navigation agent. It follows a controlled multi-step
            workflow: read the patient manifest, choose relevant FHIR resource types, retrieve only those
            resources, extract intermediate clinical facts, then synthesize a grounded answer.
          </p>
          <p>
            Every answer is built from structured claims linked to retrieved facts and checked by a
            deterministic verifier before display. Sources map directly to FHIR resources in the local
            store.
          </p>
          <ul className="list-disc space-y-1 pl-5 text-[12.5px] text-ink-500">
            <li>Clinical mode keeps the stage minimal; open “Full answer &amp; sources” for details.</li>
            <li>Education mode expands the step trace and intermediate facts automatically.</li>
            <li>Debug mode adds raw event payloads, retrieval gaps, parse errors, and rejected claims.</li>
          </ul>
          <p className="rounded-lg border border-caution-500/30 bg-caution-50 px-3.5 py-2.5 text-[12px] text-caution-700">
            Synthetic data only. Research and educational prototype — not medical advice and not for
            clinical use.
          </p>
        </div>
        <div className="flex justify-end border-t hairline bg-ink-50/60 px-6 py-3">
          <button
            onClick={onClose}
            className="focus-ring rounded-lg bg-ink-900 px-4 py-2 text-[13px] font-medium text-ink-50 transition-colors hover:bg-signal-700"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
