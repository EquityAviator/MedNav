# Local helper scripts

Run these from the repo root with `backend/.venv` Python unless stated otherwise.

## Seed synthetic patient (P0-3)

```bash
backend/.venv/Scripts/python.exe scripts/seed_sample_patient.py \
  --fhir-base-url http://127.0.0.1:8082/fhir
```

Loads `scripts/sample_data/patient_pat_001_bundle.json` (synthetic Patient + HbA1c
Observation + diabetes Condition + metformin MedicationRequest).

## Tool-call reliability probe (P0-6)

Run from `backend/`:

```bash
./.venv/Scripts/python.exe -m app.eval.tool_call_probe \
  --backend "lm_studio=http://127.0.0.1:1234/v1=medgemma-2-e4b-it" \
  --backend "ollama=http://127.0.0.1:11434/v1=medgemma2:e4b" \
  --trials 5 \
  --output ../tests/tool_call_probe_lm_studio_<date>.json
```

10 prompts × 5 trials per backend: structured-call %, text-fallback %,
unparseable %, schema-valid %, expected-match %, median latency, and the 80% gate
flags. Results are recorded in `docs/status/PROJECT_STATE.md` §7.

## Frozen evaluation set (P4-1)

```bash
backend/.venv/Scripts/python.exe scripts/run_eval.py \
  --out tests/eval_results_<date>.json
```

Runs `tests/eval_set.yaml` (30 queries / 4 personas) against the live backend.
`--persona`, `--limit`, and `--include-setup-cases` are available. Cases needing
special setup (FHIR down, injected record text) are skipped by default. The
frozen set is never modified; results are written to `tests/eval_results_<date>.json`.

## Offline verification (P4-2)

```bash
backend/.venv/Scripts/python.exe scripts/verify_offline.py \
  --out tests/offline_verification_<date>.json
```

Runs a real query while sampling Windows TCP connections for the MedNav
processes and checks configured URLs; verdict PASS means no non-loopback
traffic and no external endpoint override.
