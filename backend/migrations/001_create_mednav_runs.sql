-- MedNav local run history (PostgreSQL, single-tenant, loopback only).
-- Replaces the prototype's Supabase table. Synthetic data only.

CREATE TABLE IF NOT EXISTS mednav_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id text NOT NULL UNIQUE,
  patient_id text NOT NULL,
  query text NOT NULL,
  mode text,
  status text NOT NULL,
  answer_state text,
  steps jsonb NOT NULL DEFAULT '[]'::jsonb,
  events jsonb NOT NULL DEFAULT '[]'::jsonb,
  result jsonb,
  error text,
  started_at timestamptz NOT NULL,
  completed_at timestamptz,
  total_latency_ms integer,
  backend text,
  backend_model text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_mednav_runs_patient ON mednav_runs (patient_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_mednav_runs_started ON mednav_runs (started_at DESC);
