# Resume here: code vs MedGemma vs hybrid test

Paused 2026-12-23. **The full comparison has not been run yet. There are no results to quote.**

## Goal

Measure what MedGemma adds: the same questions answered by code only, MedGemma only and the hybrid, on 20 synthetic patients. Report it honestly, even where MedGemma does not win.

## Done

- 20 Synthea patients, 10,973 records: `tests/fixtures_rich/` (ids `syn-01`…`syn-20`; the `pat-00x` fixtures are unchanged).
- 252 questions, answers computed from the raw records without app code: `tests/ablation_set.json` (built by `tests/infra/build_ablation_set.py`). 45 pilot questions (`syn-01`–`syn-03`) and 207 held-out test questions.
- Runner `tests/infra/run_ablation.py`, grader `tests/infra/grade_ablation.py`.
- Bugs found on long records and fixed, each with a regression test:
  1. The record overview read only the first page (20 records), wrong for 20 of 20 patients.
  2. MedGemma was given lab codes without names, so it picked the first code.
  3. Only the newest 20 records of a type were read, so old active conditions looked absent. Code now reads up to 200; what MedGemma sees is still capped at 3,000 tokens, ongoing records first.
  4. Vaccine lookups by code failed (HTTP 400); codes the patient does not have are now dropped.
  5. The checker rejected true trends that cited the two results but not the computed trend.
  6. If MedGemma's answer is unusable, the computed trend is shown instead of nothing.
  7. "Not in the record" in plain prose is accepted (most cases) instead of 20–45 s of retries.
- Last checks: 414 backend tests pass; checker attack set 126/126 false blocked, 49/49 true kept.

## Rule for a fair test

Tune only on the pilot patients. **Do not look at or tune on the 207 held-out questions before the full run.** If app code changes after the full run, generate new patients for a new test.

## Pilot so far (hybrid, 17 of 45 questions, stopped early): 11 correct

Seen in the wrong or missing ones. The first three are the router (code) taking a question it only half understands, before MedGemma gets it:

- a017 "latest HbA1c and latest LDL": the router fetched only HbA1c.
- a012 "on medicine for high blood pressure": the router fetched blood pressure readings, not medicines. It also took 40 s because the "not in the record" pattern missed the wording.
- a015 "bad cholesterol": the router chose total cholesterol instead of LDL.
- a016 "three-month average sugar test": MedGemma chose glucose instead of HbA1c.
- a008 "when did the obesity start": MedGemma chose body weight instead of the condition.
- a013 "using an inhaler" (none on record): no verified answer. Cause not checked.
- a003 "how old when obesity was first recorded": only the birth date was fetched; no code computes an age at a past date.

## Next steps

1. Start HAPI on 8082, then load both data sets (HAPI keeps data in memory only, so it is empty after a restart).
2. Open LM Studio with `medgemma-2-e4b-it` loaded.
3. Fix the router so it leaves two-item and mixed questions to MedGemma (a012, a015, a017). Add tests.
4. Run the pilot into a **new** folder, grade it, read the wrong answers.
5. Run the 207 held-out questions once. It resumes if interrupted, as long as the app code has not changed.
6. Re-run the frozen 84-run eval, then write the results into `docs/design/09_Hybrid_MedGemma_Agent_Design.md`.

Estimated 1–1.5 hours, mostly MedGemma's running time.

```
# from your local clone of hapi-fhir-jpaserver-starter
mvn -q -o spring-boot:run "-Dspring-boot.run.arguments=--server.port=8082 --server.address=127.0.0.1"
backend/.venv/Scripts/python.exe tests/infra/import_synthea.py load
backend/.venv/Scripts/python.exe tests/infra/run_ablation.py .agent/scratch/ablation_pilot4 --split pilot
backend/.venv/Scripts/python.exe tests/infra/grade_ablation.py .agent/scratch/ablation_pilot4 --split pilot
backend/.venv/Scripts/python.exe tests/infra/run_ablation.py test_results/ablation --split test
backend/.venv/Scripts/python.exe tests/infra/grade_ablation.py test_results/ablation --split test
```

The existing `pat-00x` fixtures load with `tests/infra/load_fixtures.py`.

## Known limits to state with the results

- The questions and the grader were written by the same author as the app fixes.
- The grader is lenient about extra true but irrelevant medicines in an answer.
- "MedGemma only" still uses code to read FHIR and turn records into sentences; it has no router, computed facts or checker.
- Corrupted-claim check over all saved runs: 2,887 of 2,906 blocked. The 19 misses are 15 unnamed medicines with another record's date and 4 swapped names after a correct code.
