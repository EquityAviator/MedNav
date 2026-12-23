# ADR-003: Local HAPI Verification via Maven on Alternate Loopback Port

- **Date:** 2026-12-15
- **Status:** Accepted (local environment workaround; defaults unchanged)
- **Deciders:** Coding Agent

## Context

The design baseline puts HAPI FHIR on `127.0.0.1:8080` via Docker with embedded
H2. On the current machine:

- Port `8080` is occupied by Jenkins (Jetty, login-protected). It must not be
  stopped.
- Docker Desktop cannot start inside the sandbox because `wsl.exe` is blocked
  by security policy (program blacklist).

Live verification of the FHIR client and end-to-end agent was still required
for P0-3 and P1.

## Decision

1. Keep **code defaults unchanged**: `FHIR_BASE_URL_DEFAULT` remains
   `http://127.0.0.1:8080/fhir` and `docker-compose.yml` still maps
   `127.0.0.1:8080:8080`.
2. For local verification only, run the official
   `hapi-fhir-jpaserver-starter` from source with Maven on
   `127.0.0.1:8082` (H2 in-memory), and point the local runtime settings
   (`data/settings.json`, gitignored) at `http://127.0.0.1:8082/fhir`.
   The FHIR base URL remains fully configurable, so no code change was needed.
3. Seed synthetic data with `scripts/seed_sample_patient.py`.
4. HAPI compatibility fixes discovered live (applied in code, not workarounds):
   - `Patient` search with `_sort=-_lastUpdated` returns 0 results on HAPI, so
     `list_patients` sends only a bounded `_count`.
   - `Condition` rejects `_sort=-date` (HAPI-1194); the resource tool maps
     `Condition -> -recorded-date`, default `-date` for other types.

## Consequences

- Live P0-3/P1 verification succeeded against real HAPI FHIR R4 (4.0.1).
- The Maven-run server is in-memory: data is lost when the process stops.
  Normal deployments should use `docker-compose.yml` on a free port 8080 once
  Docker/WSL is available or Jenkins is moved.
- Local runtime state (`data/settings.json`) currently points to port 8082.
