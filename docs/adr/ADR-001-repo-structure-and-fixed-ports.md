# ADR-001: Repository Structure and Fixed Ports

- **Date:** 2026-12-15
- **Status:** Accepted
- **Deciders:** Design baseline v1.3 (Architecture §4.6, §6.1, §7; Backlog P0-1)

## Context

MedNav needs a single repository containing the FastAPI backend, the Next.js
frontend, local FHIR infrastructure, tests, and the agent's persistent state.
Ports must be fixed up front to avoid collisions with common local LLM servers,
and every service must bind to loopback by default.

## Decision

1. **Monorepo layout** at the project root:
   - `backend/` – FastAPI + LangGraph app (`app/`), tests (`tests/`)
   - `frontend/` – Next.js 15 App Router app (`src/`)
   - `tests/` – cross-cutting evaluation assets (frozen `eval_set.yaml` later)
   - `scripts/` – local helper scripts
   - `docs/adr/`, `.agent/archive/` – decision records and session archives
2. **Fixed ports (all bound to `127.0.0.1`):**
   | Service | Address |
   |---|---|
   | FastAPI backend | `127.0.0.1:8000` |
   | Next.js frontend | `127.0.0.1:3000` |
   | HAPI FHIR | `127.0.0.1:8080` (`/fhir`) |
   | vLLM (external) | `127.0.0.1:8001` |
   | llama.cpp server (external) | `127.0.0.1:8081` |
3. **Configuration** lives in `.env` (from `.env.example`); no LLM server or
   FHIR URL is hardcoded in application code. Defaults live in
   `backend/app/config/defaults.py`.
4. **FHIR** runs via `docker-compose.yml` using `hapiproject/hapi:latest` with
   embedded file-based H2 backed by the `hapi_data` volume.
5. **Frontend dev/start scripts** pin host `127.0.0.1` and port `3000`; CORS
   on the backend will be locked to `http://127.0.0.1:3000`.

## Consequences

- Both apps share one repo and one `.gitignore`, while keeping independent
  dependency trees.
- The LLM server stays outside Docker, so endpoint changes are config-only.
- HAPI data survives container recreate; resetting requires removing the volume.
- P0-1 creates the skeleton only; module files are docstring placeholders until
  their backlog items are implemented.
