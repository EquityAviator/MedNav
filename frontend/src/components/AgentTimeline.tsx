"use client";

import { motion, AnimatePresence } from "framer-motion";
import { useState } from "react";
import type { Mode, StepKind, TraceStep } from "@/types/mednav";

interface AgentTimelineProps {
  steps: TraceStep[];
  mode: Mode;
  running?: boolean;
}

const KIND_DOT: Record<StepKind, string> = {
  manifest: "bg-ink-700",
  plan: "bg-ink-700",
  fetch: "bg-signal-500",
  summarize: "bg-signal-500",
  synthesis: "bg-vital-500",
};

export function AgentTimeline({ steps, mode, running = false }: AgentTimelineProps) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [userCollapsed, setUserCollapsed] = useState<boolean | null>(null);

  if (steps.length === 0) return null;

  const defaultOpen = mode !== "clinical";
  const collapsed = userCollapsed === null ? !defaultOpen : userCollapsed;
  const doneCount = steps.filter((s) => s.status === "done").length;

  const toggle = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <section className="panel overflow-hidden">
      <button
        onClick={() => setUserCollapsed(!collapsed)}
        aria-expanded={!collapsed}
        className="focus-ring flex w-full items-center justify-between px-5 py-3 text-left transition-colors hover:bg-ink-50/60"
      >
        <span className="flex items-center gap-3">
          <span className="eyebrow">Agent Progress</span>
          <span className="font-mono text-[10.5px] text-ink-400">
            {doneCount}/{steps.length}
          </span>
          {running && (
            <span className="flex items-center gap-1 font-mono text-[9.5px] uppercase tracking-widest text-signal-600">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-signal-500" />
              live
            </span>
          )}
        </span>
        <svg
          width="12"
          height="12"
          viewBox="0 0 12 12"
          className={`text-ink-400 transition-transform duration-300 ${collapsed ? "" : "rotate-180"}`}
          aria-hidden
        >
          <path d="M2 4l4 4 4-4" stroke="currentColor" strokeWidth="1.5" fill="none" strokeLinecap="round" />
        </svg>
      </button>

      <AnimatePresence initial={false}>
        {!collapsed && (
          <motion.ol
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.28, ease: [0.32, 0.72, 0, 1] }}
            className="overflow-hidden border-t hairline px-5 py-4"
          >
            {steps.map((step, i) => (
              <StepRow
                key={step.id}
                step={step}
                index={i}
                isLast={i === steps.length - 1}
                mode={mode}
                expanded={expanded.has(step.id)}
                onToggle={() => toggle(step.id)}
              />
            ))}
          </motion.ol>
        )}
      </AnimatePresence>
    </section>
  );
}

function StepRow({
  step,
  index,
  isLast,
  mode,
  expanded,
  onToggle,
}: {
  step: TraceStep;
  index: number;
  isLast: boolean;
  mode: Mode;
  expanded: boolean;
  onToggle: () => void;
}) {
  const isActive = step.status === "active";
  const hasDetails = Boolean(step.intermediateSummary || step.raw);
  const autoExpand = mode !== "clinical" && step.status === "done";
  const isOpen = expanded || autoExpand;

  return (
    <motion.li
      initial={{ opacity: 0, x: -8 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ delay: Math.min(index * 0.04, 0.25), duration: 0.3 }}
      className="relative flex gap-3.5 pb-5 last:pb-0"
    >
      {!isLast && <span className="absolute left-[7px] top-5 h-full w-px bg-ink-100" aria-hidden />}

      <span className="relative z-10 mt-1 flex h-[15px] w-[15px] shrink-0 items-center justify-center">
        {step.status === "done" ? (
          <span className={`h-[9px] w-[9px] rounded-full ${KIND_DOT[step.kind]}`} />
        ) : (
          <span className="relative flex h-3.5 w-3.5">
            <span className="absolute h-full w-full animate-pulse-ring rounded-full bg-signal-400" />
            <span className="h-3.5 w-3.5 rounded-full border-2 border-signal-500 bg-white" />
          </span>
        )}
      </span>

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3">
          <span
            className={`text-[13.5px] font-medium tracking-tight ${
              isActive ? "text-signal-700" : step.status === "done" ? "text-ink-900" : "text-ink-300"
            }`}
          >
            {step.label}
          </span>
        </div>
        <p className="mt-0.5 text-[12.5px] leading-relaxed text-ink-400">{step.detail}</p>

        {hasDetails && (
          <button
            onClick={onToggle}
            aria-expanded={isOpen}
            className="focus-ring mt-1 inline-flex items-center gap-1 rounded font-mono text-[11px] font-medium text-signal-600 transition-colors hover:text-signal-800"
          >
            <svg
              width="9"
              height="9"
              viewBox="0 0 12 12"
              className={`transition-transform duration-200 ${isOpen ? "rotate-180" : ""}`}
              aria-hidden
            >
              <path d="M2 4l4 4 4-4" stroke="currentColor" strokeWidth="1.8" fill="none" strokeLinecap="round" />
            </svg>
            {isOpen ? "collapse" : "expand"}
          </button>
        )}

        <AnimatePresence initial={false}>
          {isOpen && step.status === "done" && hasDetails && (
            <motion.div
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              transition={{ duration: 0.25, ease: [0.32, 0.72, 0, 1] }}
              className="overflow-hidden"
            >
              <div className="mt-2 space-y-2 rounded-lg border border-ink-100 bg-ink-50/70 p-3">
                {step.intermediateSummary && (
                  <p className="break-words text-[12.5px] leading-relaxed text-ink-700">
                    {step.intermediateSummary}
                  </p>
                )}
                {step.raw && mode === "debug" && (
                  <pre className="scrollbar-slim max-h-56 overflow-auto rounded-md bg-ink-950 p-3 font-mono text-[11px] leading-relaxed text-ink-100">
                    {step.raw}
                  </pre>
                )}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </motion.li>
  );
}
