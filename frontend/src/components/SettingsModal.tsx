"use client";

import { motion } from "framer-motion";
import { CheckCircle2, Loader2, X, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { testFhir, testLlm, updateConfig, type ConfigUpdate } from "@/lib/api";
import type { CapabilityReport, ConfigPublic, FHIRHealth } from "@/types/mednav";

interface SettingsModalProps {
  open: boolean;
  initial: ConfigPublic | null;
  onClose: () => void;
  onSaved: (config: ConfigPublic) => void;
}

interface Draft {
  presetId: string;
  baseUrl: string;
  apiKey: string;
  model: string;
  temperature: number;
  maxTokens: number;
  fhirBaseUrl: string;
  allowExternal: boolean;
  clearKey: boolean;
}

function draftFromConfig(config: ConfigPublic): Draft {
  const matched = config.presets.find((p) => p.base_url === config.llm.base_url);
  return {
    presetId: matched?.id ?? "custom",
    baseUrl: config.llm.base_url,
    apiKey: "",
    model: config.llm.model,
    temperature: config.llm.temperature,
    maxTokens: config.llm.max_tokens,
    fhirBaseUrl: config.fhir_base_url,
    allowExternal: config.allow_external_endpoints,
    clearKey: false,
  };
}

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : "Request failed";
}

export function SettingsModal({ open, initial, onClose, onSaved }: SettingsModalProps) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [llmReport, setLlmReport] = useState<CapabilityReport | null>(null);
  const [fhirReport, setFhirReport] = useState<FHIRHealth | null>(null);
  const [testingLlm, setTestingLlm] = useState(false);
  const [testingFhir, setTestingFhir] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [llmError, setLlmError] = useState<string | null>(null);
  const [fhirError, setFhirError] = useState<string | null>(null);

  useEffect(() => {
    if (open && initial) {
      setDraft(draftFromConfig(initial));
      setLlmReport(null);
      setFhirReport(null);
      setLlmError(null);
      setFhirError(null);
      setError(null);
    }
  }, [open, initial]);

  if (!open) return null;

  const preset = initial?.presets.find((p) => p.id === draft?.presetId) ?? null;
  const apiKeySet = initial?.llm.api_key_set ?? false;

  const set = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((prev) => (prev ? { ...prev, [key]: value } : prev));

  const applyPreset = (presetId: string) => {
    if (!draft || !initial) return;
    const selected = initial.presets.find((p) => p.id === presetId);
    setDraft({
      ...draft,
      presetId,
      baseUrl: selected?.base_url ? selected.base_url : draft.baseUrl,
      model: selected?.example_model ? selected.example_model : draft.model,
      clearKey: false,
    });
  };

  const llmPayload = () => {
    if (!draft) return {};
    return {
      base_url: draft.baseUrl.trim(),
      model: draft.model.trim(),
      temperature: draft.temperature,
      max_tokens: draft.maxTokens,
      ...(draft.apiKey.trim() ? { api_key: draft.apiKey.trim() } : {}),
    };
  };

  const runTestLlm = async () => {
    if (!draft) return;
    setTestingLlm(true);
    setLlmError(null);
    setLlmReport(null);
    try {
      setLlmReport(await testLlm(llmPayload()));
    } catch (err) {
      setLlmError(errorMessage(err));
    } finally {
      setTestingLlm(false);
    }
  };

  const runTestFhir = async () => {
    if (!draft) return;
    setTestingFhir(true);
    setFhirError(null);
    setFhirReport(null);
    try {
      setFhirReport(await testFhir(draft.fhirBaseUrl.trim() || undefined));
    } catch (err) {
      setFhirError(errorMessage(err));
    } finally {
      setTestingFhir(false);
    }
  };

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    setError(null);
    try {
      const llm: NonNullable<ConfigUpdate["llm"]> = llmPayload();
      if (draft.clearKey) llm.api_key = "";
      const saved = await updateConfig({
        llm,
        fhir_base_url: draft.fhirBaseUrl.trim(),
        allow_external_endpoints: draft.allowExternal,
      });
      onSaved(saved);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-ink-950/40 p-4 pt-[6vh] backdrop-blur-sm"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Settings"
    >
      <motion.div
        initial={{ opacity: 0, y: 16, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ type: "spring", stiffness: 320, damping: 28 }}
        className="w-full max-w-2xl overflow-hidden rounded-2xl border border-ink-200/70 bg-white shadow-lift"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b hairline px-6 py-4">
          <div>
            <h2 className="font-serif text-lg font-medium tracking-tight text-ink-900">Configuration</h2>
            <p className="mt-0.5 font-mono text-[10px] uppercase tracking-widest text-ink-400">
              LLM endpoint · FHIR endpoint · privacy
            </p>
          </div>
          <button
            onClick={onClose}
            aria-label="Close settings"
            className="focus-ring rounded-lg p-1.5 text-ink-400 transition-colors hover:bg-ink-100 hover:text-ink-700"
          >
            <X className="h-[18px] w-[18px]" strokeWidth={1.8} />
          </button>
        </div>

        {!initial || !draft ? (
          <div className="px-6 py-10 text-center text-[13px] text-ink-500">
            Configuration is unavailable — the backend could not be reached.
          </div>
        ) : (
          <>
            <div className="scrollbar-slim max-h-[62vh] space-y-5 overflow-y-auto px-6 py-5">
              {initial.show_external_endpoint_banner && (
                <div className="rounded-lg border border-caution-500/40 bg-caution-50 px-4 py-2.5 text-[12px] leading-relaxed text-caution-700">
                  External endpoints are currently enabled. Patient data could leave this machine when a
                  non-loopback URL is used.
                </div>
              )}

              <Field label="LLM Provider Preset">
                <select
                  value={draft.presetId}
                  onChange={(e) => applyPreset(e.target.value)}
                  className={inputCls}
                >
                  {initial.presets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>
                {preset && (
                  <span className="mt-1 block font-mono text-[10.5px] text-ink-400">
                    {preset.id === "custom"
                      ? "Enter any OpenAI-compatible /v1 endpoint."
                      : preset.requires_api_key
                        ? "API key required for this provider (comparison only)."
                        : "Local server — API key not required."}
                  </span>
                )}
              </Field>

              <Field label="LLM Base URL" mono>
                <input
                  value={draft.baseUrl}
                  onChange={(e) => set("baseUrl", e.target.value)}
                  placeholder="http://127.0.0.1:1234/v1"
                  className={`${inputCls} font-mono text-[12.5px]`}
                  spellCheck={false}
                />
              </Field>

              <div className="grid gap-5 sm:grid-cols-2">
                <Field
                  label="Model"
                  mono
                  hint="Exact model identifier exposed by the server."
                >
                  <input
                    value={draft.model}
                    onChange={(e) => set("model", e.target.value)}
                    placeholder="medgemma-2-e4b-it"
                    className={`${inputCls} font-mono text-[12.5px]`}
                    spellCheck={false}
                  />
                </Field>
                <Field
                  label="API Key"
                  hint={
                    apiKeySet
                      ? "A key is stored locally. Leave blank to keep it; type a new value to replace it."
                      : "Optional — stored locally only; never logged."
                  }
                >
                  <input
                    type="password"
                    value={draft.apiKey}
                    onChange={(e) => {
                      set("apiKey", e.target.value);
                      if (e.target.value) set("clearKey", false);
                    }}
                    placeholder={apiKeySet ? "•••••••• (stored)" : "••••••••"}
                    className={`${inputCls} font-mono text-[12.5px]`}
                    autoComplete="off"
                  />
                  {apiKeySet && (
                    <label className="mt-1.5 flex items-center gap-2 text-[11.5px] text-ink-500">
                      <input
                        type="checkbox"
                        checked={draft.clearKey}
                        onChange={(e) => set("clearKey", e.target.checked)}
                        className="accent-critical-600"
                      />
                      Clear stored API key on save
                    </label>
                  )}
                </Field>
              </div>

              <div className="grid gap-5 sm:grid-cols-2">
                <Field label="FHIR Base URL" mono>
                  <input
                    value={draft.fhirBaseUrl}
                    onChange={(e) => set("fhirBaseUrl", e.target.value)}
                    placeholder="http://127.0.0.1:8080/fhir"
                    className={`${inputCls} font-mono text-[12.5px]`}
                    spellCheck={false}
                  />
                </Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field label={`Temperature — ${draft.temperature.toFixed(1)}`}>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.1}
                      value={draft.temperature}
                      onChange={(e) => set("temperature", Number(e.target.value))}
                      className="mt-2 w-full accent-signal-600"
                    />
                  </Field>
                  <Field label="Max Tokens">
                    <input
                      type="number"
                      min={64}
                      max={8192}
                      value={draft.maxTokens}
                      onChange={(e) => set("maxTokens", Number(e.target.value) || 2048)}
                      className={inputCls}
                    />
                  </Field>
                </div>
              </div>

              <label className="flex items-start gap-2.5 rounded-lg border border-ink-100 bg-ink-50/70 px-4 py-3">
                <input
                  type="checkbox"
                  checked={draft.allowExternal}
                  onChange={(e) => set("allowExternal", e.target.checked)}
                  className="mt-0.5 accent-signal-600"
                />
                <span>
                  <span className="block text-[12.5px] font-medium text-ink-700">
                    Allow external endpoints (non-loopback)
                  </span>
                  <span className="mt-0.5 block text-[11.5px] leading-relaxed text-ink-400">
                    Off by default. When enabled, non-loopback LLM or FHIR URLs are permitted and a
                    persistent banner is shown across the app.
                  </span>
                </span>
              </label>

              <div className="space-y-3 rounded-lg border border-ink-100 bg-ink-50/70 px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={runTestLlm}
                    disabled={testingLlm || !draft.baseUrl.trim() || !draft.model.trim()}
                    className="focus-ring inline-flex items-center gap-1.5 rounded-lg border border-ink-200 bg-white px-3 py-1.5 font-mono text-[11.5px] font-medium text-ink-600 transition-colors hover:border-signal-400 hover:text-signal-700 disabled:opacity-50"
                  >
                    {testingLlm && <Loader2 className="h-3 w-3 animate-spin" />}
                    TEST LLM
                  </button>
                  <button
                    onClick={runTestFhir}
                    disabled={testingFhir || !draft.fhirBaseUrl.trim()}
                    className="focus-ring inline-flex items-center gap-1.5 rounded-lg border border-ink-200 bg-white px-3 py-1.5 font-mono text-[11.5px] font-medium text-ink-600 transition-colors hover:border-signal-400 hover:text-signal-700 disabled:opacity-50"
                  >
                    {testingFhir && <Loader2 className="h-3 w-3 animate-spin" />}
                    TEST FHIR
                  </button>
                  <span className="text-[11px] text-ink-400">
                    Tests unsaved values without persisting them.
                  </span>
                </div>

                {llmError && <p className="text-[12px] text-critical-600">{llmError}</p>}
                {llmReport && (
                  <div className="grid gap-1 rounded-md border border-ink-100 bg-white px-3 py-2.5 font-mono text-[11px] text-ink-600 sm:grid-cols-2">
                    <Flag ok={llmReport.api_reachable} label="API reachable" />
                    <Flag ok={llmReport.tools_supported_structured} label="Structured tool calls" />
                    <Flag ok={llmReport.tools_supported_text_fallback} label="Text-fallback tool calls" />
                    <Flag ok={llmReport.json_schema_supported} label="JSON schema output" />
                    <div className="sm:col-span-2 text-ink-400">
                      backend: {llmReport.backend}
                      {llmReport.backend_model ? ` · ${llmReport.backend_model}` : ""} ·{" "}
                      {llmReport.latency_ms}ms ·{" "}
                      {llmReport.supported ? (
                        <span className="text-vital-600">supported</span>
                      ) : (
                        <span className="text-critical-600">unsupported</span>
                      )}
                    </div>
                  </div>
                )}

                {fhirError && <p className="text-[12px] text-critical-600">{fhirError}</p>}
                {fhirReport && (
                  <div className="rounded-md border border-ink-100 bg-white px-3 py-2.5 font-mono text-[11px] text-ink-600">
                    <Flag ok={fhirReport.reachable && fhirReport.status === "ok"} label="FHIR reachable" />
                    <span className="mt-1 block text-ink-400">
                      {fhirReport.fhir_version ? `FHIR ${fhirReport.fhir_version} · ` : ""}
                      {fhirReport.software ?? "FHIR server"} · {fhirReport.latency_ms}ms
                      {fhirReport.error ? ` · ${fhirReport.error}` : ""}
                    </span>
                  </div>
                )}
              </div>

              {error && (
                <div className="rounded-lg border border-critical-500/30 bg-critical-50 px-4 py-2.5 text-[12.5px] text-critical-700">
                  {error}
                </div>
              )}
            </div>

            <div className="flex items-center justify-between gap-2 border-t hairline bg-ink-50/60 px-6 py-4">
              <button
                onClick={() => {
                  setDraft(draftFromConfig(initial));
                  setLlmReport(null);
                  setFhirReport(null);
                  setLlmError(null);
                  setFhirError(null);
                  setError(null);
                }}
                className="focus-ring rounded-lg border border-ink-200 bg-white px-4 py-2 text-[13px] font-medium text-ink-500 transition-colors hover:bg-ink-100"
              >
                Reset
              </button>
              <div className="flex gap-2">
                <button
                  onClick={onClose}
                  className="focus-ring rounded-lg border border-ink-200 bg-white px-4 py-2 text-[13px] font-medium text-ink-500 transition-colors hover:bg-ink-100"
                >
                  Cancel
                </button>
                <button
                  onClick={save}
                  disabled={saving}
                  className="focus-ring inline-flex items-center gap-1.5 rounded-lg bg-ink-900 px-4 py-2 text-[13px] font-medium text-ink-50 transition-colors hover:bg-signal-700 disabled:opacity-60"
                >
                  {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Save
                </button>
              </div>
            </div>
          </>
        )}
      </motion.div>
    </div>
  );
}

const inputCls =
  "focus-ring w-full rounded-lg border border-ink-200 bg-white px-3 py-2 text-[13.5px] text-ink-800";

function Field({
  label,
  hint,
  mono,
  children,
}: {
  label: string;
  hint?: string;
  mono?: boolean;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className={`mb-1.5 block ${mono ? "eyebrow" : "text-[12px] font-medium text-ink-500"}`}>
        {label}
      </span>
      {children}
      {hint && <span className="mt-1 block text-[11.5px] leading-relaxed text-ink-400">{hint}</span>}
    </label>
  );
}

function Flag({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      {ok ? (
        <CheckCircle2 className="h-3.5 w-3.5 text-vital-600" strokeWidth={2} />
      ) : (
        <XCircle className="h-3.5 w-3.5 text-critical-500" strokeWidth={2} />
      )}
      <span className={ok ? "text-ink-700" : "text-ink-400"}>{label}</span>
    </span>
  );
}
