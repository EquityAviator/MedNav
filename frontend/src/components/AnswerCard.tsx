"use client";

import { motion, AnimatePresence } from "framer-motion";
import { Info, ShieldCheck, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { ANSWER_STATE_LABEL, answerSourceLabel } from "@/lib/trace";
import type { Mode, RunView } from "@/types/mednav";

interface AnswerCardProps {
  run: RunView;
  mode: Mode;
}

const BADGE_CLASS: Record<string, string> = {
  grounded: "border-vital-500/40 bg-vital-50 text-vital-700",
  no_data: "border-caution-500/40 bg-caution-50 text-caution-700",
  pending: "border-caution-500/40 bg-caution-50 text-caution-700",
  source_unavailable: "border-critical-500/40 bg-critical-50 text-critical-700",
  synthesis_failed: "border-critical-500/40 bg-critical-50 text-critical-700",
};

export function AnswerCard({ run, mode }: AnswerCardProps) {
  const [openSources, setOpenSources] = useState<Set<string>>(new Set());

  if (run.status === "running") return null;

  if (run.status === "error" && !run.result) {
    return (
      <motion.section
        role="alert"
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        className="rounded-xl border border-critical-500/30 bg-critical-50 p-5"
      >
        <div className="flex items-start gap-3">
          <TriangleAlert className="mt-0.5 h-[18px] w-[18px] shrink-0 text-critical-600" strokeWidth={1.8} />
          <div>
            <h3 className="font-mono text-[12px] font-semibold uppercase tracking-widest text-critical-700">
              Navigation Fault
            </h3>
            <p className="mt-1.5 whitespace-pre-wrap text-[13.5px] leading-relaxed text-critical-700/90">
              {run.error ?? "The agent run failed."}
            </p>
            <p className="mt-2 font-mono text-[11px] text-critical-600/70">
              recovery: retry query · check settings · verify FHIR + model connection
            </p>
          </div>
        </div>
      </motion.section>
    );
  }

  const result = run.result;
  if (!result) return null;

  const state = result.answer_state;
  const grounded = state === "grounded";
  const critical = state === "source_unavailable" || state === "synthesis_failed";
  const paragraphs = (result.final_answer ?? "").split("\n\n").filter((p) => p.trim().length > 0);
  const badgeClass = BADGE_CLASS[state] ?? "border-ink-200 bg-white text-ink-500";
  const synthesisEvent = [...run.events]
    .reverse()
    .find((event) => event.type === "step_complete" && event.step === "final_synthesis");
  const usedIds = new Set(result.claims.flatMap((claim) => claim.derived_ids ?? []));
  const usedDerived = (result.derived_facts ?? []).filter((fact) => usedIds.has(fact.id));
  const usage = synthesisEvent?.data?.usage as
    | { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number }
    | undefined;

  const toggleSource = (key: string) =>
    setOpenSources((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  return (
    <motion.section
      aria-label="Answer"
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, ease: [0.22, 1, 0.36, 1] }}
      className="space-y-4"
    >
      <div className="panel overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b hairline px-5 py-3 sm:px-6">
          <h2 className="eyebrow">Clinical Answer</h2>
          <div className="flex items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-widest ${badgeClass}`}
            >
              {grounded ? (
                <ShieldCheck className="h-3 w-3" strokeWidth={2} />
              ) : critical ? (
                <TriangleAlert className="h-3 w-3" strokeWidth={2} />
              ) : (
                <Info className="h-3 w-3" strokeWidth={2} />
              )}
              {ANSWER_STATE_LABEL[state] ?? state}
            </span>
            <span className="font-mono text-[10px] uppercase tracking-widest text-ink-300">
              run {run.id.slice(-6)}
            </span>
          </div>
        </div>

        <div className="px-5 py-6 sm:px-7">
          {grounded ? (
            <>
              <div className="space-y-3 border-l-2 border-signal-300 pl-4">
                {paragraphs.map((para, i) => (
                  <p key={i} className="font-serif text-[16px] leading-[1.7] text-ink-700">
                    {para}
                  </p>
                ))}
              </div>
              {answerSourceLabel(result.answer_source) && (
                <p className="mt-3 font-mono text-[10.5px] text-ink-400">{answerSourceLabel(result.answer_source)}</p>
              )}
              {usedDerived.length > 0 && (
                <div className="mt-4 rounded-lg border border-ink-100 bg-ink-50/60 px-3.5 py-2.5">
                  <div className="eyebrow mb-1.5">Computed by code from the record</div>
                  <ul className="space-y-1 text-[12.5px] leading-relaxed text-ink-600">
                    {usedDerived.map((fact) => (
                      <li key={fact.id}>
                        <span className="mr-1.5 rounded border border-ink-200 bg-white px-1 font-mono text-[9.5px] text-ink-400">
                          {fact.id}
                        </span>
                        {fact.text}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {result.claims.length > 0 && (
                <div className="mt-6">
                  <div className="mb-2.5 flex items-center gap-2">
                    <span className="h-px flex-1 bg-ink-100" />
                    <span className="eyebrow">Verified Claims</span>
                    <span className="h-px flex-1 bg-ink-100" />
                  </div>
                  <ul className="grid gap-2 sm:grid-cols-2">
                    {result.claims.map((claim, i) => (
                      <motion.li
                        key={i}
                        initial={{ opacity: 0, y: 6 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ delay: 0.12 + i * 0.06, duration: 0.3 }}
                        className="flex items-start gap-2.5 rounded-lg border border-ink-100 bg-ink-50/60 px-3.5 py-2.5 text-[13px] leading-relaxed text-ink-700"
                      >
                        <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-signal-500" />
                        <span className="min-w-0">
                          <span className="block">{claim.text}</span>
                          {claim.fact_ids.length > 0 && (
                            <span className="mt-1 flex flex-wrap gap-1">
                              {claim.fact_ids.map((fid) => (
                                <span
                                  key={fid}
                                  className="rounded border border-ink-200 bg-white px-1 font-mono text-[9.5px] text-ink-400"
                                >
                                  {fid}
                                </span>
                              ))}
                            </span>
                          )}
                        </span>
                      </motion.li>
                    ))}
                  </ul>
                  {result.rejected_claims.length > 0 && (
                    <p className="mt-3 font-mono text-[10.5px] text-caution-700">
                      {result.rejected_claims.length} unsupported claim(s) removed by the deterministic verifier.
                    </p>
                  )}
                </div>
              )}
            </>
          ) : (
            <div
              className={`rounded-lg border p-4 ${
                critical
                  ? "border-critical-500/30 bg-critical-50/70"
                  : "border-caution-500/30 bg-caution-50/70"
              }`}
            >
              <div className="flex items-start gap-3">
                {critical ? (
                  <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-critical-600" strokeWidth={1.9} />
                ) : (
                  <Info className="mt-0.5 h-4 w-4 shrink-0 text-caution-600" strokeWidth={1.9} />
                )}
                <div className="min-w-0">
                  <h3
                    className={`font-mono text-[11.5px] font-semibold uppercase tracking-widest ${
                      critical ? "text-critical-700" : "text-caution-700"
                    }`}
                  >
                    {ANSWER_STATE_LABEL[state] ?? state}
                  </h3>
                  <div
                    className={`mt-2 space-y-2 whitespace-pre-wrap text-[13.5px] leading-relaxed ${
                      critical ? "text-critical-700/90" : "text-caution-700/90"
                    }`}
                  >
                    {paragraphs.map((para, i) => (
                      <p key={i}>{para}</p>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

          <div className="mt-5 flex flex-wrap items-center gap-2 font-mono text-[10.5px] text-ink-300">
            {run.latencyMs != null && <span>{run.latencyMs}ms</span>}
            {run.latencyMs != null && <span>·</span>}
            <span>{run.steps.length} steps</span>
            {result.backend && (
              <>
                <span>·</span>
                <span>
                  {result.backend}
                  {result.backend_model ? ` / ${result.backend_model}` : ""}
                </span>
              </>
            )}
            {grounded && result.claim_stats.pre_verifier != null && (
              <>
                <span>·</span>
                <span>
                  claims {result.claim_stats.post_verifier ?? 0}/{result.claim_stats.pre_verifier}
                </span>
              </>
            )}
            <span>·</span>
            <span>synthetic record · not medical advice</span>
          </div>

          {result.truncation_notes.length > 0 && (
            <div className="mt-3 rounded-lg border border-caution-500/30 bg-caution-50/60 px-3.5 py-2.5 text-[12px] leading-relaxed text-caution-700">
              {result.truncation_notes.map((note, i) => (
                <p key={i}>{note}</p>
              ))}
            </div>
          )}

          {mode === "debug" && (
            <div className="mt-4 space-y-2 rounded-lg border border-ink-100 bg-ink-50/70 p-3 font-mono text-[11px] text-ink-500">
              <div>
                backend: {result.backend || "n/a"} · model: {result.backend_model || "n/a"}
              </div>
              {usage && (usage.prompt_tokens != null || usage.completion_tokens != null) && (
                <div>
                  tokens: {usage.prompt_tokens ?? 0}p/{usage.completion_tokens ?? 0}c
                  {usage.total_tokens != null ? ` (${usage.total_tokens} total)` : ""}
                </div>
              )}
              {result.retrieval_gaps.length > 0 && (
                <div className="text-caution-700">retrieval_gaps: {result.retrieval_gaps.join(" | ")}</div>
              )}
              {result.parse_errors.length > 0 && (
                <div className="text-caution-700">parse_errors: {result.parse_errors.join(" | ")}</div>
              )}
              {result.rejected_claims.length > 0 && (
                <pre className="scrollbar-slim max-h-48 overflow-auto rounded bg-ink-950 p-2 text-[10.5px] text-ink-100">
                  {JSON.stringify(result.rejected_claims, null, 2)}
                </pre>
              )}
            </div>
          )}
        </div>
      </div>

      {result.sources.length > 0 && (
        <div className="panel overflow-hidden">
          <div className="border-b hairline px-5 py-3">
            <div className="flex items-center justify-between">
              <h2 className="eyebrow">Evidence</h2>
              <span className="font-mono text-[10.5px] text-ink-400">
                {result.sources.length} FHIR resource{result.sources.length === 1 ? "" : "s"}
              </span>
            </div>
          </div>

          <ul className="divide-y hairline">
            {result.sources.map((src, i) => {
              const key = `${src.resource_type}/${src.resource_id}`;
              const open = openSources.has(key);
              return (
                <motion.li
                  key={key}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: 0.15 + i * 0.05 }}
                >
                  <button
                    onClick={() => toggleSource(key)}
                    aria-expanded={open}
                    className="focus-ring flex w-full items-start gap-3 px-5 py-3.5 text-left transition-colors hover:bg-signal-50/50"
                  >
                    <span className="mt-px rounded border border-signal-500/30 bg-signal-50 px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wide text-signal-700">
                      {src.resource_type}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block text-[13.5px] font-medium text-ink-800">
                        {src.label ?? src.resource_id}
                      </span>
                      <span className="mt-0.5 block font-mono text-[10.5px] text-ink-400">{key}</span>
                    </span>
                    <svg
                      width="12"
                      height="12"
                      viewBox="0 0 12 12"
                      className={`mt-1 text-ink-300 transition-transform duration-200 ${open ? "rotate-180" : ""}`}
                      aria-hidden
                    >
                      <path d="M2 4l4 4 4-4" stroke="currentColor" strokeWidth="1.5" fill="none" strokeLinecap="round" />
                    </svg>
                  </button>
                  <AnimatePresence initial={false}>
                    {open && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: "auto", opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.25, ease: [0.32, 0.72, 0, 1] }}
                        className="overflow-hidden"
                      >
                        <div className="space-y-1.5 border-t hairline bg-ink-50/50 px-5 py-3 text-[12.5px] leading-relaxed text-ink-500">
                          <p>
                            FHIR reference:{" "}
                            <span className="font-mono text-[11.5px] text-ink-700">{key}</span>
                          </p>
                          <p>
                            This resource was retrieved from the local FHIR store and used to extract the
                            clinical facts cited above.
                          </p>
                          {mode === "debug" && (
                            <pre className="scrollbar-slim overflow-x-auto rounded-md bg-ink-950 p-3 font-mono text-[11px] leading-relaxed text-ink-100">
                              {JSON.stringify(src, null, 2)}
                            </pre>
                          )}
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </motion.li>
              );
            })}
          </ul>
        </div>
      )}
    </motion.section>
  );
}
