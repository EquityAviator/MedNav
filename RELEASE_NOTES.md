# MedNav v1.0.0 – Release Notes

**Released:** 2026-12-16  
**Status:** Research prototype for local use. Synthetic data only; not for clinical use. These notes describe v1.0.0; see `README.md` for the current state.

## Highlights

- **Local, offline-first EHR Navigator agent** following the official MedGemma multi-step pattern: manifest → plan → targeted FHIR retrieval + intermediate fact summarization → grounded synthesis.
- **Configurable OpenAI-compatible LLM client** with schema normalization, tool-call fallback parser (structured → text JSON → narrowed retry), startup capability probe, optional structured output, loopback privacy guard, and optional SQLite response cache.
- **LangGraph agent** with typed `AgentState` and reducer fields, deterministic plan validation, code-enforced 3,000-token context ceiling, structured claims with a deterministic verifier, and four distinct honest terminals (`no_data`, `source_unavailable`, `synthesis_failed`, `clarify`).
- **Stage-first clinical UI** (ported from the updated prototype): animated SSE-driven data flow, persistent patient context rail, free-text query input, live timeline, answer card with sources and verified claims, Clinical/Education/Debug modes, settings with connection tests, JSON + Markdown export, fully responsive, all fonts/artwork bundled locally.
- **Local persistence:** HAPI FHIR R4 (Docker or Maven fallback) with embedded H2; PostgreSQL run history (replaces Supabase); optional SQLite LLM cache.
- **Verification:** 102 backend tests; frozen 30-query eval set with **28/28 runnable cases passing**; tool-call validity 100%; offline check PASS; full validation report in `docs/testing/VALIDATION_REPORT.md`.

## Quick start

```powershell
# 1) Configure: copy .env.example to .env, set LLM/FHIR/DATABASE URLs
# 2) Install dependencies (backend/.venv, frontend/node_modules), start HAPI + LM Studio + PostgreSQL
# 3) One command:
.\scripts\start_mednav.ps1 -Check          # status only
.\scripts\start_mednav.ps1 -Start          # launch backend + frontend if ports are free
# Open http://127.0.0.1:3000
```

See `README.md` for full setup and troubleshooting.

## Known limitations

- Single backend validated (LM Studio + Unsloth MedGemma 2 E4B GGUF). Second-backend parity intentionally not run.
- Two setup-dependent eval cases (FHIR-down, prompt-injection record text) are skipped by default; use `scripts/run_eval.py --include-setup-cases` after preparing those environments.
- Median end-to-end latency ~41s; p95 ~123s on reasoning-heavy multi-resource queries (see `tests/performance_report.json`).
- `json_schema` structured output is not supported by this backend; claims use structured tool calls instead (verified 100% validity).
- Browser-level screen-reader/keyboard sweep recommended manually; headless browser rendering is blocked in the build sandbox.

## Verification artifacts

- `docs/testing/VALIDATION_REPORT.md` – Phase 5 gates matrix and UI review
- `tests/eval_results_final_2026-12-16.json` – final frozen eval results
- `tests/performance_report.json` – latency and tool-call metrics
- `tests/offline_verification_2026-12-16.json` – no external TCP traffic
- `docs/adr/` – ADR-001..004 (structure, LLM transport, local HAPI fallback, PostgreSQL)
