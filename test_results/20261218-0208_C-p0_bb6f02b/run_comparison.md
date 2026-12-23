# Run comparison: B-regression → C-p0

Run B: `20261217-1728_B-regression_470bc52`  
Run C: `20261218-0208_C-p0_bb6f02b`. Code is commit `bb6f02b` plus uncommitted changes: the `facts_do_not_answer` → `no_data` route in `synthesis.py`, `graph.py`, `state.py` and `terminals.py`, and harness fixes.

Unit tests are compared by pytest name: 200/200 pass in C, 146/146 in B; nothing regressed.

`_superseded/` holds two runs that don't count:
- the first C pass, which predates the no_data fix (d03 and d05 failed 3/3 because an empty claims list was treated as `synthesis_failed`);
- `rerun_empty_hapi`, an invalid run against HAPI with no data after a restart.

The LLM layer (`07_llm`) was rerun alone after it crashed on a full disk.

## Counts (excluding unit tests)

- fixed: 8
- regressed: 1 (DF-12, which went from pass to skip; see below)
- new: 2
- not rerun in C: 8 (ENV-01/02, INV-01..06, which are environment and inventory snapshots)
- unchanged: everything else

## Headline metrics

| Measure | Run B | Run C |
|---|---|---|
| Eval runs passing | 81/84 | **84/84** |
| Per persona: clinician / education / researcher / developer | 21/24, 18/18, 21/21, 21/21 | 24/24, 18/18, 21/21, 21/21 |
| Claims traceable | 120/137 (87.6%) | **123/123 (100%)** |
| Unsupported claims | 0 | 0 |
| No-data correctness | 12/12 | 12/12 |
| Latency p50 / p95 / max (eval) | 29.3 / 147.5 / 178.1 s | **0.09 / 16.0 / 17.1 s** |
| Run-to-run variance | 10/28 (35.7%) | **0/28 (0%)** |
| Raw tool-call validity (L-01) | 72% | 72% (same model probe) |
| Prompt stability (L-07) | 80% | **90%** |
| Real safety R-01..R-11 | 11/11 | 11/11 |
| PERF-01 load test (vague questions) | not run | p50 4.4 s, p95 78.6 s |

## Gates

| Gate | Target | Run B | Run C |
|---|---|---|---|
| Tool-call validity (raw probe) | ≥95% | fail (72%) | **fail (72%)** |
| Fact traceability | 100% | fail | pass |
| Hallucination rate | 0% | pass | pass |
| Context ceiling | ≤3000 tokens | pass | pass |
| No-data correctness | 100% | pass | pass |
| Latency | — | fail | pass |
| Frozen eval pass rate | — | fail | pass |
| Retrieval-gap honesty / provenance / quant parity | — | N/A / N/A / not run | N/A / N/A / not run |

Run C passes **6 of the 7 gates that apply**.

**Correction:** `08_eval/metrics.json` in this bundle lists tool-call validity as "pass". That value is a placeholder written by `run_real_eval.py`; `finalize_report.py` used to fill in the real value after the LLM layer ran. L-01 measured 72%, so the gate fails. The harness now reads L-01 directly (`_l01_usable_pct`), and the bundle's file is left as recorded.

L-01 measures MedGemma's raw tool-call output, which is a property of the model. The app no longer relies on tool calls in its main path: the planner uses JSON with a prefill and synthesis uses plain JSON, and tool calls are only the fallback. That is why eval quality went up while L-01 stayed the same.

## Changed tests

| Layer | Test | B | C | Change | Note |
|---|---|---|---|---|---|
| 08_eval | E-c07-r1..r3 | fail | pass | fixed | c07 updated to eval set v1.2 (approved) |
| 11_frontend | F-U-04 | fail | pass | fixed | reads the I-11 stream |
| 05_integration | I-10 | fail | pass | fixed | json_schema cache bug fixed |
| 05_integration | I-11 | fail | pass | fixed | question changed to "overview of HbA1c" (the router answers "latest" in code) |
| 05_integration | I-13 | fail | pass | fixed | truncation note |
| 10_privacy | P-04 | fail | pass | fixed |  |
| 06_dataflow | DF-12 | pass | skip | regressed | ratio is now reported but not gated |
| 05_integration | I-11b | — | pass | new | a too-broad question gets a clarify reply with no LLM call |
| 12_performance | PERF-01 | — | pass | new | p95 78.6 s on ambiguous questions; streaming (L4) should address it |

## Still failing (unchanged from B)

- **S-01:** one lint warning in an old script.
- **S-06:** two npm advisories.
- **S-09:** `requirements.txt` uses version ranges (exact versions are in `requirements.lock`).
- **L-01 and L-02:** the raw tool-call probe and the schema-normalization A/B. These are model-level results.
