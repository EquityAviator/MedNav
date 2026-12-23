# ADR-004: Local PostgreSQL for Run History (Replaces Supabase)

- **Date:** 2026-12-16
- **Status:** Accepted
- **Deciders:** Coding Agent + user request ("instead of Supabase can't we use PostgreSQL")

## Context

The UI prototype persisted completed runs to Supabase (cloud-hosted Postgres)
with RLS and anon keys. MedNav's privacy/offline baseline forbids patient data
leaving the machine and requires no external calls after setup. A local
PostgreSQL 18 server is already running on `127.0.0.1:5432` (trust auth for
localhost) on this machine.

## Decision

1. Use **local PostgreSQL** database `mednav` on `127.0.0.1:5432` via
   `DATABASE_URL` (default `postgresql://postgres@127.0.0.1:5432/mednav`).
2. Schema in `backend/migrations/001_create_mednav_runs.sql`:
   `mednav_runs` with `run_id` (unique), `patient_id`, `query`, `mode`,
   `status`, `answer_state`, `steps`/`events`/`result` (jsonb), `error`,
   timestamps, latency, backend attribution; index on `(patient_id, started_at desc)`.
3. Backend `app/db/run_store.py` uses psycopg 3 (sync, called via
   `asyncio.to_thread`), validates the DB URL is loopback unless
   `ALLOW_EXTERNAL_ENDPOINTS` is enabled, and creates the schema lazily
   (idempotent).
4. Endpoints: `POST /api/runs`, `GET /api/runs?patient_id=&limit=`,
   `GET /api/runs/{run_id}`. If PostgreSQL is unavailable the API returns 503
   and the UI silently degrades to no history (queries never break).
5. Frontend saves completed runs after the SSE result arrives and restores the
   latest run for the selected patient; the details panel lists recent queries
   from PostgreSQL. No Supabase SDK, anon key, or RLS is used.
6. Single-tenant local deployment: no RLS/roles; synthetic data only.

## Consequences

- Run history survives reloads and stays entirely local.
- Local Postgres is optional at runtime; without it the app remains fully usable.
- Schema changes must be applied to the local `mednav` database (migration file
  is applied automatically on first store use).
