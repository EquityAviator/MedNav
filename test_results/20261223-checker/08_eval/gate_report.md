# Run CHECKER Frozen Eval Gate Report

Generated 2026-12-23T01:38:17.863499+00:00. Backend: `real:lm_studio/medgemma-2-e4b-it/Q4_K_XL`.

| Gate | Measured | Target | Result | Evidence |
|---|---|---|---|---|
| Tool-call validity | not measured: 07_llm/probe_results.json missing | >=95% | not_measured | 07_llm/probe_results.json#L-01 |
| Fact traceability | 90/96 claims supported | 100% | fail | 08_eval/metrics.json |
| Hallucination rate | 0/96 unsupported claims | 0% | pass | 08_eval/metrics.json |
| Context ceiling | 486 estimated FHIR tokens | <=3000 | pass | 08_eval/metrics.json |
| Retrieval-gap honesty | 0/0 gaps stated | 100% | not_applicable | 08_eval/metrics.json |
| No-data correctness | 9/9 | 100% | pass | 08_eval/metrics.json |
| Provenance separation | not_applicable | N/A in v1 | not_applicable | Protocol §13.3 |
| Latency complete | p50=1669ms p95=11674ms | <60-90s | pass | 08_eval/metrics.json |
| Frozen eval pass rate | 84/84 run checks | report | pass | 08_eval/metrics.json |
| Quant parity | not_run | <=5 points delta | not_measured | 07_llm/quant_comparison.json |

## Notes

- Tool-call validity gate is taken from §11 raw-output probe L-01 because the application does not expose B6/B8 model-call wire traces for eval queries.
- The application does not pass a seed to the model; config temperature was requested as 0. Application nodes pass temperature 0.0 explicitly, with one retry at 0.3 on a failed tool call (app/agent/llm_calls.py); config temperature does not drive node calls.
- Claim verification is post-hoc against raw FHIR resources fetched by source id from HAPI; the result payload does not expose fact_id→source mapping, so verification uses the full source set per query.
