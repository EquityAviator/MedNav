"use client";

import { AnimatePresence, motion } from "framer-motion";
import { ArrowDownToLine, CircleHelp, CornerDownLeft, Settings2 } from "lucide-react";
import { useState } from "react";
import { answerSourceLabel, deriveActiveKind, deriveDraftAnswer, deriveFlowEdge } from "@/lib/trace";
import type { FlowEdge, Mode, PatientContext, RunView, StepKind } from "@/types/mednav";

interface NavigatorStageProps {
  patient: PatientContext | null;
  run: RunView | null;
  mode: Mode;
  tasks: string[];
  onAsk: (query: string) => void;
  onModeChange: (mode: Mode) => void;
  onChangePatient: () => void;
  onOpenSettings: () => void;
  onExportJson: () => void;
  onExportMarkdown: () => void;
  onOpenAbout: () => void;
  onShowDetails: () => void;
}

const FLOW_COPY: Record<StepKind, { title: string; items: string[] }> = {
  manifest: {
    title: "Read patient manifest",
    items: ["Index available resources", "Build navigation map", "Identify relevant types"],
  },
  plan: {
    title: "Choose relevant resources",
    items: ["Review question intent", "Select resource types", "Prepare tool request"],
  },
  fetch: {
    title: "Get patient resources",
    items: ["Tool call generated", "Request structured data", "Receive FHIR resource"],
  },
  summarize: {
    title: "Extract clinical facts",
    items: ["Resource received", "Condense relevant values", "Pass facts to synthesis"],
  },
  synthesis: {
    title: "Generate final answer",
    items: ["Combine sourced facts", "Check answer coverage", "Return to clinician"],
  },
};

export function NavigatorStage({
  patient,
  run,
  mode,
  tasks,
  onAsk,
  onModeChange,
  onChangePatient,
  onOpenSettings,
  onExportJson,
  onExportMarkdown,
  onOpenAbout,
  onShowDetails,
}: NavigatorStageProps) {
  const running = run?.status === "running";
  const activeKind = running ? deriveActiveKind(run?.events ?? []) : null;
  const edge = running ? deriveFlowEdge(run?.events ?? []) : null;
  const hasOutcome = Boolean(run && run.status !== "running" && (run.result || run.status === "error"));
  const draftAnswer = running ? deriveDraftAnswer(run?.events ?? []) : null;
  const activeTask = run?.query;
  const flowKey = activeKind ?? edge ?? "flow";
  const [draft, setDraft] = useState("");
  const [exportOpen, setExportOpen] = useState(false);

  return (
    <div className="min-h-screen bg-[#f6f8fa] px-2 py-2 text-ink-900 sm:px-5 sm:py-5">
      <div className="mx-auto flex min-h-[calc(100vh-16px)] max-w-[1450px] flex-col overflow-hidden rounded-[18px] border-2 border-ink-900 bg-white shadow-[0_18px_70px_-32px_rgba(21,36,43,0.45)] sm:min-h-[calc(100vh-24px)] sm:rounded-[28px] sm:border-[3px] lg:min-h-[calc(100vh-40px)]">
        <div className="flex items-center justify-between gap-2 border-b border-ink-100 px-3 py-2.5 sm:px-8 sm:py-3">
          <div className="flex items-center gap-3">
            <span className="h-2 w-2 rounded-full bg-signal-500 shadow-[0_0_0_4px_rgba(47,138,129,0.1)]" />
            <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-ink-400 sm:text-[10px] sm:tracking-[0.18em]">
              MedNav / EHR Navigator
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <div className="hidden items-center rounded-full border border-ink-100 bg-white p-0.5 sm:flex">
              {(["clinical", "education", "debug"] as Mode[]).map((option) => (
                <button
                  key={option}
                  onClick={() => onModeChange(option)}
                  className={`focus-ring rounded-full px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider transition-colors ${
                    mode === option ? "bg-ink-900 text-white" : "text-ink-400 hover:text-ink-700"
                  }`}
                >
                  {option}
                </button>
              ))}
            </div>
            <select
              aria-label="Interface mode (compact)"
              value={mode}
              onChange={(e) => onModeChange(e.target.value as Mode)}
              className="focus-ring rounded-md border border-ink-200 bg-white px-1.5 py-1 font-mono text-[10px] uppercase text-ink-600 sm:hidden"
            >
              {(["clinical", "education", "debug"] as Mode[]).map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
            <span className="hidden font-mono text-[10px] uppercase tracking-widest text-ink-300 lg:inline">
              synthetic data · demo
            </span>
            <div className="relative">
              <button
                onClick={() => setExportOpen((open) => !open)}
                disabled={!run?.result}
                aria-label="Export answer"
                aria-expanded={exportOpen}
                title="Export trace (JSON) or clinical note (Markdown)"
                className="focus-ring rounded-full p-2 text-ink-400 transition-colors hover:bg-ink-50 hover:text-signal-700 disabled:opacity-30"
              >
                <ArrowDownToLine className="h-4 w-4" strokeWidth={1.7} />
              </button>
              {exportOpen && run?.result && (
                <div className="absolute right-0 top-full z-30 mt-1 w-48 overflow-hidden rounded-lg border border-ink-200 bg-white shadow-lift">
                  <button
                    onClick={() => {
                      onExportJson();
                      setExportOpen(false);
                    }}
                    className="focus-ring block w-full px-3 py-2 text-left text-[12px] text-ink-600 transition-colors hover:bg-signal-50 hover:text-signal-700"
                  >
                    Trace (JSON)
                  </button>
                  <button
                    onClick={() => {
                      onExportMarkdown();
                      setExportOpen(false);
                    }}
                    className="focus-ring block w-full border-t border-ink-100 px-3 py-2 text-left text-[12px] text-ink-600 transition-colors hover:bg-signal-50 hover:text-signal-700"
                  >
                    Clinical note (Markdown)
                  </button>
                </div>
              )}
            </div>
            <button
              onClick={onOpenSettings}
              aria-label="Open settings"
              className="focus-ring rounded-full p-2 text-ink-400 transition-colors hover:bg-ink-50 hover:text-signal-700"
            >
              <Settings2 className="h-4 w-4" strokeWidth={1.7} />
            </button>
            <button
              onClick={onOpenAbout}
              aria-label="About this demo"
              className="focus-ring rounded-full p-2 text-ink-400 transition-colors hover:bg-ink-50 hover:text-signal-700"
            >
              <CircleHelp className="h-4 w-4" strokeWidth={1.7} />
            </button>
          </div>
        </div>

        <div className="flex flex-1 flex-col lg:flex-row">
          <aside className="w-full border-b border-ink-100 bg-[#fbfcfc] px-4 py-4 sm:px-6 sm:py-6 lg:w-[270px] lg:shrink-0 lg:border-b-0 lg:border-r lg:px-8 lg:py-9">
            <div className="flex items-start justify-between lg:block">
              <div>
                <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-ink-400">
                  Clinician
                </div>
                <div className="mt-2 flex items-center gap-3 sm:mt-3 lg:mt-5 lg:block">
                  <img
                    src="/brand/clinician.svg"
                    alt="Clinician illustration"
                    className="h-14 w-14 shrink-0 rounded-full border border-ink-200 object-cover object-top shadow-[0_8px_18px_-13px_rgba(21,36,43,0.65)] sm:h-[80px] sm:w-[80px] lg:h-[92px] lg:w-[92px]"
                  />
                  <div className="min-w-0 lg:mt-4">
                    <div className="truncate text-[13px] font-medium text-ink-800 sm:text-[14px]">Dr. Elena Park</div>
                    <div className="mt-0.5 font-mono text-[10px] text-ink-400">GENERAL MEDICINE</div>
                  </div>
                </div>
              </div>
              <button
                onClick={onChangePatient}
                className="focus-ring mt-1 max-w-[150px] truncate rounded-lg border border-ink-200 bg-white px-3 py-2 font-mono text-[10px] uppercase tracking-wider text-ink-500 transition-colors hover:border-signal-400 hover:text-signal-700 sm:max-w-[180px] lg:mt-5 lg:w-full lg:max-w-none"
              >
                {patient?.name ?? "Select record"}
              </button>
            </div>

            <div className="mt-4 sm:mt-7 lg:mt-12">
              <div className="mb-3 font-mono text-[10px] uppercase tracking-[0.18em] text-ink-400">
                Select a task
              </div>
              {patient ? (
                <div className="flex gap-2 overflow-x-auto pb-1 lg:block lg:space-y-2.5 lg:overflow-visible lg:pb-0">
                  {tasks.slice(0, 2).map((task) => {
                    const selected = activeTask === task;
                    return (
                      <button
                        key={task}
                        onClick={() => onAsk(task)}
                        disabled={running}
                        className={`focus-ring min-w-[205px] shrink-0 rounded-[16px] border px-3 py-2.5 text-left text-[12px] leading-[1.45] transition-all sm:min-w-[220px] sm:px-4 lg:min-w-0 lg:py-3 lg:text-[13px] ${
                          selected
                            ? "border-signal-300 bg-signal-50 text-signal-800 shadow-[0_5px_16px_-10px_rgba(47,138,129,0.6)]"
                            : "border-ink-200 bg-white text-ink-600 hover:border-signal-300 hover:bg-signal-50/50"
                        } disabled:cursor-wait disabled:opacity-70`}
                      >
                        {task}
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div className="space-y-3">
                  <p className="text-[12.5px] leading-relaxed text-ink-400">
                    Select a synthetic record from the local FHIR store to begin navigation.
                  </p>
                  <button
                    onClick={onChangePatient}
                    className="focus-ring w-full rounded-[16px] border border-ink-900 bg-ink-900 px-4 py-2.5 text-[12.5px] font-medium text-white transition-colors hover:bg-signal-700"
                  >
                    Select record
                  </button>
                </div>
              )}
            </div>

            {patient && (
              <div className="mt-4 lg:mt-6">
                <div className="mb-2 font-mono text-[10px] uppercase tracking-[0.18em] text-ink-400">
                  Ask a question
                </div>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const question = draft.trim();
                    if (!patient || running || question.length <= 3) return;
                    onAsk(question);
                    setDraft("");
                  }}
                  className="panel flex items-end gap-1.5 p-1.5"
                >
                  <textarea
                    rows={2}
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        const question = draft.trim();
                        if (!patient || running || question.length <= 3) return;
                        onAsk(question);
                        setDraft("");
                      }
                    }}
                    disabled={running}
                    placeholder="Ask about labs, medications, encounters…"
                    aria-label="Clinical question"
                    className="focus-ring min-w-0 flex-1 resize-none bg-transparent px-2.5 py-2 text-[12px] leading-relaxed text-ink-800 placeholder:text-ink-300 disabled:cursor-wait disabled:opacity-50"
                  />
                  <button
                    type="submit"
                    disabled={running || draft.trim().length <= 3}
                    className="focus-ring mb-0.5 inline-flex h-8 shrink-0 items-center gap-1 rounded-lg bg-ink-900 px-2.5 font-mono text-[10px] font-medium uppercase tracking-wider text-ink-50 transition-colors hover:bg-signal-700 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Ask
                    <CornerDownLeft className="h-3 w-3" strokeWidth={1.8} />
                  </button>
                </form>
              </div>
            )}

            {patient && (
              <div className="mt-8 hidden border-t border-ink-100 pt-4 lg:block">
                <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink-300">
                  Record context
                </div>
                <div className="mt-2 font-mono text-[10px] leading-relaxed text-ink-400">
                  {patient.mrn}
                  <br />
                  {patient.age != null ? `${patient.age}y` : "Age n/a"} · {patient.sex}
                  <br />
                  {patient.conditions[0] ?? "No active conditions recorded"}
                </div>
              </div>
            )}
          </aside>

          <section className="relative flex min-w-0 flex-1 flex-col overflow-hidden bg-[radial-gradient(ellipse_at_52%_44%,rgba(47,138,129,0.06),transparent_54%)]">
            <div className="px-3 pt-5 text-center sm:px-8 sm:pt-8">
              <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink-400 sm:text-[10px] sm:tracking-[0.18em]">
                EHR Navigator Agent
              </div>
              <NavigatorMark active={Boolean(running)} />
            </div>

            <div className="mx-auto mt-1 w-full max-w-[920px] sm:mt-0">
              <div className="relative mx-auto h-[300px] w-full sm:h-[380px] lg:h-[400px]">
                {running && edge && <FlowPaths key={flowKey} edge={edge} running />}
                <NodeCard
                  type="model"
                  active={Boolean(running && (edge === "model-to-fhir" || edge === "model-to-answer"))}
                />
                <NodeCard type="ehr" active={Boolean(running && edge === "fhir-to-model")} />
                <FlowStack kind={activeKind} running={Boolean(running)} />
              </div>
              <AnimatePresence>
                {hasOutcome && run && (
                  <div className="relative z-10 mx-auto w-full max-w-[640px] px-3 pb-3 sm:px-4 sm:pb-5">
                    <CompactAnswer run={run} onShowDetails={onShowDetails} />
                  </div>
                )}
                {!hasOutcome && draftAnswer && (
                  <div className="relative z-10 mx-auto w-full max-w-[640px] px-3 pb-3 sm:px-4 sm:pb-5">
                    <DraftAnswer text={draftAnswer} />
                  </div>
                )}
              </AnimatePresence>
            </div>

            <div className="mt-auto px-3 pb-4 text-center sm:px-8 sm:pb-8">
              <AnimatePresence mode="wait">
                <motion.div
                  key={run?.status ?? "idle"}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  className="font-mono text-[10px] uppercase tracking-[0.12em] text-ink-300 sm:text-[10px] sm:tracking-[0.15em]"
                >
                  {running
                    ? "agent is navigating the record"
                    : run?.result
                      ? "source-backed answer ready"
                      : run?.status === "error"
                        ? "navigation halted · open details for recovery"
                        : patient
                          ? "select a task to begin"
                          : "select a record to begin"}
                </motion.div>
              </AnimatePresence>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

function NavigatorMark({ active }: { active: boolean }) {
  return (
    <motion.img
      src="/brand/agent.svg"
      alt="EHR Navigator Agent"
      className="mx-auto mt-1 h-[64px] w-[72px] object-contain sm:mt-2 sm:h-[92px] sm:w-[100px]"
      animate={active ? { scale: [1, 1.045, 1], opacity: [0.9, 1, 0.9] } : { scale: 1, opacity: 1 }}
      transition={{ duration: 2.2, repeat: active ? Infinity : 0, ease: "easeInOut" }}
    />
  );
}

function MedGemmaMark() {
  return (
    <img
      src="/brand/model.svg"
      alt="MedGemma"
      className="h-[56px] w-[78px] object-contain sm:h-[72px] sm:w-[98px] lg:h-[82px] lg:w-[112px]"
    />
  );
}

function EhrMark() {
  return (
    <img
      src="/brand/records.svg"
      alt="FHIR Store"
      className="h-[56px] w-[58px] object-contain sm:h-[72px] sm:w-[74px] lg:h-[84px] lg:w-[88px]"
    />
  );
}

function NodeCard({ type, active }: { type: "model" | "ehr"; active: boolean }) {
  const model = type === "model";
  return (
    <motion.div
      animate={{
        boxShadow: active
          ? "0 0 0 2px rgba(62,120,216,0.25), 0 16px 35px -20px rgba(62,120,216,0.6)"
          : "0 0 0 1px rgba(21,36,43,0.04)",
      }}
      className={`absolute top-[105px] flex h-[130px] w-[102px] flex-col items-center justify-center rounded-[18px] border bg-white/90 sm:top-[145px] sm:h-[150px] sm:w-[130px] sm:rounded-[22px] lg:top-[170px] lg:h-[170px] lg:w-[150px] ${
        model ? "left-[3%] sm:left-[8%] lg:left-[13%]" : "right-[3%] sm:right-[8%] lg:right-[13%]"
      } ${active ? "border-[#9ec2ff]" : "border-ink-100"}`}
    >
      {model ? <MedGemmaMark /> : <EhrMark />}
      <div className="mt-2 text-center text-[11px] font-medium leading-tight text-ink-900 sm:text-[13px] lg:text-[14px]">
        {model ? "MedGemma" : "Local EHR"}
      </div>
      <div className="mt-1 text-center font-mono text-[10px] uppercase tracking-wider text-ink-400 sm:text-[10px] lg:text-[10px]">
        {model ? "local model" : "FHIR Store"}
      </div>
    </motion.div>
  );
}

function FlowPaths({ edge, running }: { edge: FlowEdge; running: boolean }) {
  if (!edge) return null;

  const segments: Record<Exclude<FlowEdge, null>, string[]> = {
    "model-to-fhir": [
      "M 250 255 C 320 190, 380 115, 460 96",
      "M 460 96 C 540 115, 600 190, 670 255",
    ],
    "fhir-to-model": [
      "M 670 255 C 600 190, 540 115, 460 96",
      "M 460 96 C 380 115, 320 190, 250 255",
    ],
    "model-to-answer": ["M 460 96 C 460 170, 460 255, 460 348"],
  };
  const paths = segments[edge];
  const speed = edge === "model-to-answer" ? 1.8 : edge === "model-to-fhir" ? 1.55 : 1.35;
  const color = edge === "model-to-fhir" ? "#3E78D8" : edge === "model-to-answer" ? "#35A853" : "#F05A16";
  const markerId = `arrow-head-${edge}`;
  const filterId = `packet-glow-${edge}`;

  return (
    <svg
      className="pointer-events-none absolute inset-0 h-full w-full overflow-visible"
      viewBox="0 0 920 430"
      preserveAspectRatio="xMidYMid meet"
      aria-hidden
    >
      <defs>
        <filter id={filterId} x="-100%" y="-100%" width="300%" height="300%">
          <feGaussianBlur stdDeviation="4" result="blur" />
          <feMerge>
            <feMergeNode in="blur" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
        <marker id={markerId} markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
          <path d="M0 0 7 3.5 0 7Z" fill={color} />
        </marker>
      </defs>
      {paths.map((path, segmentIndex) => (
        <g key={path}>
          <path
            d={path}
            fill="none"
            stroke={color}
            strokeOpacity="0.13"
            strokeWidth="12"
            strokeLinecap="round"
            filter={`url(#${filterId})`}
          />
          <path
            d={path}
            fill="none"
            stroke={color}
            strokeOpacity="0.55"
            strokeWidth="2.5"
            strokeDasharray="1 9"
            strokeLinecap="round"
            markerEnd={`url(#${markerId})`}
          />
          {running &&
            Array.from({ length: 5 }).map((_, index) => (
              <circle
                key={`${edge}-${segmentIndex}-${index}`}
                r={index === 0 ? 7.5 : 4.5}
                fill={color}
                filter={`url(#${filterId})`}
                opacity={index === 0 ? 0.95 : 0.7}
              >
                <animateMotion
                  dur={`${speed + (index % 2) * 0.16}s`}
                  begin={`${-(index * 0.22 + segmentIndex * 0.7)}s`}
                  repeatCount="indefinite"
                  path={path}
                />
              </circle>
            ))}
        </g>
      ))}
    </svg>
  );
}

function FlowStack({ kind, running }: { kind: StepKind | null; running: boolean }) {
  const state = kind ? FLOW_COPY[kind] : null;
  if (!state) return null;
  return (
    <div className="absolute left-1/2 top-[145px] w-[168px] -translate-x-1/2 text-center sm:top-[195px] sm:w-[220px] lg:top-[214px] lg:w-[270px]">
      <AnimatePresence mode="wait">
        <motion.div
          key={state.title}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ duration: 0.25 }}
        >
          <div className="rounded-[9px] bg-[#78c6e4] px-2 py-1.5 text-[11px] font-semibold text-ink-900 shadow-[0_8px_18px_-15px_rgba(25,96,122,0.7)] sm:px-3 sm:py-2 sm:text-[13px]">
            {state.title}
          </div>
          <div className="mt-2 space-y-1.5">
            {state.items.map((item, index) => (
              <motion.div
                key={item}
                initial={{ opacity: 0 }}
                animate={{ opacity: index === 0 ? 1 : 0.75 }}
                transition={{ delay: index * 0.08 }}
                className="rounded-[7px] bg-ink-100/75 px-2 py-1 text-[10px] text-ink-600 sm:py-1.5 sm:text-[11.5px]"
              >
                {item}
                {index === 0 && running ? " …" : ""}
              </motion.div>
            ))}
          </div>
        </motion.div>
      </AnimatePresence>
    </div>
  );
}

function DraftAnswer({ text }: { text: string }) {
  return (
    <motion.div
      key="draft"
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.35 }}
      aria-live="polite"
      className="w-full rounded-[12px] border border-dashed border-signal-300 bg-white/90 px-4 py-3 text-left sm:px-5 sm:py-4"
    >
      <div className="font-mono text-[10px] uppercase tracking-[0.16em] text-signal-700">
        Quick answer · read from the record by code
      </div>
      <p className="mt-1.5 line-clamp-4 whitespace-pre-line text-[12px] leading-relaxed text-ink-700 sm:text-[13px]">
        {text}
      </p>
      <div className="mt-2 font-mono text-[10px] text-ink-400">MedGemma is writing the full answer…</div>
    </motion.div>
  );
}

function CompactAnswer({ run, onShowDetails }: { run: RunView; onShowDetails: () => void }) {
  const result = run.result;
  const fault = run.status === "error" && !result;
  const state = result?.answer_state ?? "source_unavailable";
  const critical = fault || state === "source_unavailable" || state === "synthesis_failed";
  const caution = !critical && (state === "no_data" || state === "pending");
  const toneCls = critical
    ? "border-critical-500/40 bg-critical-50"
    : caution
      ? "border-caution-500/40 bg-caution-50"
      : "border-signal-200 bg-[#e7f7fc]";
  const eyebrowCls = critical
    ? "text-critical-700"
    : caution
      ? "text-caution-700"
      : "text-signal-700";
  const title = fault
    ? "Navigation fault"
    : state === "grounded"
      ? "Final answer"
      : state === "no_data"
        ? "No matching records"
        : state === "pending"
          ? "Clarification needed"
          : state === "source_unavailable"
            ? "Source unavailable"
            : "Synthesis unavailable";
  const text = fault ? run.error ?? "The agent run failed." : result?.final_answer ?? "";

  return (
    <motion.div
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.45 }}
      className={`w-full rounded-[12px] border px-4 py-3 text-left shadow-[0_14px_35px_-24px_rgba(25,96,122,0.5)] sm:px-5 sm:py-4 ${toneCls}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className={`font-mono text-[10px] uppercase tracking-[0.16em] ${eyebrowCls}`}>{title}</div>
          <p className="mt-1.5 line-clamp-6 whitespace-pre-line text-[12px] leading-relaxed text-ink-900 sm:text-[13px]">
            {text}
          </p>
          {!fault && answerSourceLabel(result?.answer_source) && (
            <div className="mt-1.5 font-mono text-[10px] text-ink-400">{answerSourceLabel(result?.answer_source)}</div>
          )}
        </div>
      </div>
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 sm:mt-3">
        <span className="font-mono text-[10px] text-ink-400">
          {result?.backend ? `${result.backend}${result.backend_model ? ` / ${result.backend_model}` : ""}` : ""}
          {run.latencyMs != null ? ` · ${run.latencyMs}ms` : ""}
        </span>
        <button
          onClick={onShowDetails}
          className="focus-ring rounded-md border border-ink-200 bg-white/80 px-2 py-1 font-mono text-[10px] font-medium uppercase tracking-wider text-ink-600 transition-colors hover:border-signal-400 hover:text-signal-700 sm:px-2.5 sm:text-[10px]"
        >
          Full answer &amp; sources
        </button>
      </div>
    </motion.div>
  );
}
