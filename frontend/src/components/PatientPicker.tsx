"use client";

import { motion, AnimatePresence } from "framer-motion";
import { RefreshCw, Search, X } from "lucide-react";
import { useMemo, useState } from "react";
import type { PatientSummary } from "@/types/mednav";

interface PatientPickerProps {
  open: boolean;
  patients: PatientSummary[];
  loading?: boolean;
  error?: string | null;
  currentId: string | null;
  onClose: () => void;
  onSelect: (patientId: string) => void;
  onRefresh?: () => void;
}

function initials(name: string): string {
  return name
    .split(" ")
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
}

export function PatientPicker({
  open,
  patients,
  loading = false,
  error = null,
  currentId,
  onClose,
  onSelect,
  onRefresh,
}: PatientPickerProps) {
  const [query, setQuery] = useState("");

  const results = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return patients;
    return patients.filter((p) => {
      return (
        p.name.toLowerCase().includes(needle) ||
        (p.mrn ?? "").toLowerCase().includes(needle) ||
        p.id.toLowerCase().includes(needle)
      );
    });
  }, [patients, query]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-ink-950/40 p-4 pt-[10vh] backdrop-blur-sm"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Select patient"
    >
      <motion.div
        initial={{ opacity: 0, y: 16, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ type: "spring", stiffness: 320, damping: 28 }}
        className="w-full max-w-lg overflow-hidden rounded-2xl border border-ink-200/70 bg-white shadow-lift"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="border-b hairline px-6 py-5">
          <div className="flex items-start justify-between">
            <div>
              <h2 className="font-serif text-lg font-medium tracking-tight text-ink-900">Select record</h2>
              <p className="mt-0.5 text-[12.5px] text-ink-400">
                Synthetic records from the local FHIR store only.
              </p>
            </div>
            <div className="flex items-center gap-1">
              {onRefresh && (
                <button
                  onClick={onRefresh}
                  aria-label="Refresh patient list"
                  className="focus-ring rounded-lg p-1.5 text-ink-400 transition-colors hover:bg-ink-100 hover:text-ink-700"
                >
                  <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} strokeWidth={1.8} />
                </button>
              )}
              <button
                onClick={onClose}
                aria-label="Close"
                className="focus-ring rounded-lg p-1.5 text-ink-400 transition-colors hover:bg-ink-100 hover:text-ink-700"
              >
                <X className="h-4 w-4" strokeWidth={1.8} />
              </button>
            </div>
          </div>
          <div className="relative mt-4">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-300"
              strokeWidth={1.8}
            />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Name, MRN, or patient id…"
              className="focus-ring w-full rounded-lg border border-ink-200 bg-ink-50/60 py-2.5 pl-9 pr-3 text-[14px] text-ink-800 placeholder:text-ink-300"
            />
          </div>
        </div>

        <ul className="scrollbar-slim max-h-[50vh] divide-y hairline overflow-y-auto">
          <AnimatePresence initial={false}>
            {results.map((p, i) => (
              <motion.li
                key={p.id}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{ delay: Math.min(i * 0.03, 0.25) }}
              >
                <button
                  onClick={() => {
                    onSelect(p.id);
                    onClose();
                  }}
                  className={`focus-ring flex w-full items-center gap-4 px-6 py-4 text-left transition-colors hover:bg-signal-50/60 ${
                    p.id === currentId ? "bg-signal-50/50" : ""
                  }`}
                >
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-ink-900 font-mono text-[12px] text-ink-50">
                    {initials(p.name)}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-[14px] font-medium text-ink-900">{p.name}</span>
                    <span className="block font-mono text-[10.5px] text-ink-400">
                      {p.mrn ?? p.id} · {p.id}
                    </span>
                    <span className="mt-0.5 block truncate text-[12px] text-ink-500">
                      {p.age != null ? `${p.age}y` : "Age n/a"} ·{" "}
                      {p.gender ? p.gender.charAt(0).toUpperCase() + p.gender.slice(1) : "Unknown"}
                    </span>
                  </span>
                </button>
              </motion.li>
            ))}
          </AnimatePresence>

          {!loading && !error && results.length === 0 && (
            <li className="px-6 py-8 text-center font-mono text-[12px] text-ink-400">
              {patients.length === 0
                ? "No patients found in the local FHIR store."
                : `no match for “${query}”`}
            </li>
          )}
          {loading && (
            <li className="px-6 py-8 text-center font-mono text-[12px] text-ink-400">
              Loading records from FHIR…
            </li>
          )}
          {error && !loading && (
            <li className="px-6 py-8 text-center text-[12.5px] text-critical-600">{error}</li>
          )}
        </ul>
      </motion.div>
    </div>
  );
}
