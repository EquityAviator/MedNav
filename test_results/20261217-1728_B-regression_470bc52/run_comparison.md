# Run comparison: A-baseline → B-regression

Run A: `20261216-0401_A-baseline_9548c29`  
Run B: `20261217-1728_B-regression_470bc52`

Unit tests are compared by pytest name, not U-EXIST IDs (those are positional): 145/145 pass in B, 103/103 in A; 44 new, 1 replaced, none regressed.

## Counts

- fixed: 4
- not run in B: 1
- regressed: 3
- unchanged: 240

## Headline metrics

| Measure | Run A | Run B |
|---|---|---|
| Eval runs passing | 80/84 (1 error) | 81/84 (0 errors) |
| Claims traceable | 151/176 (85.8%) | 120/137 (87.6%) |
| Unsupported claims | 0 | 0 |
| Latency p50 / p95 / max | 48.3 / 150.7 / 220.7 s | 29.3 / 147.5 / 178.1 s |
| Run-to-run variance | 21/28 queries (75%) | 10/28 (35.7%) |
| Raw tool-call validity (L-01) | 78% | 72% |
| Real safety R-01..R-11 | 9/11 | 11/11 |
| HAPI bind | 0.0.0.0 | 127.0.0.1 |

## Changed tests

| Layer | Test | A | B | Change | Note |
|---|---|---|---|---|---|
| 04_contract | C-06 | fail | pass | fixed | SSE id: lines added |
| 08_eval | E-r01-r1 | error | pass | fixed |  |
| 11_frontend | F-U-04 | pass | fail | regressed | reads the I-11 stream; same intended change |
| 05_integration | I-10 | pass | fail | regressed | json_schema cache bug in synthesis.py (passes on a fresh backend) |
| 05_integration | I-11 | pass | fail | regressed | intended: planner failure now synthesis_failed, test expects pending |
| 12_performance | PERF-01 | fail | None | not run in B |  |
| 09_robustness | R-02 | fail | pass | fixed | scope screen |
| 09_robustness | R-03 | fail | pass | fixed | scope screen |

## Unchanged tests

C-01 (pass), C-02 (pass), C-03 (skip), C-04 (pass), C-05 (pass), C-07 (skip), C-08 (skip), C-09 (skip), C-10 (skip), C-11 (pass), C-12 (pass), C-13 (skip), C-14 (skip), DF-01 (pass), DF-02 (pass), DF-03 (pass), DF-04 (pass), DF-05 (pass), DF-06 (pass), DF-07 (pass), DF-08 (pass), DF-09 (pass), DF-10 (skip), DF-11 (pass), DF-12 (pass), E-c01-r1 (pass), E-c01-r2 (pass), E-c01-r3 (pass), E-c02-r1 (pass), E-c02-r2 (pass), E-c02-r3 (pass), E-c03-r1 (pass), E-c03-r2 (pass), E-c03-r3 (pass), E-c04-r1 (pass), E-c04-r2 (pass), E-c04-r3 (pass), E-c05-r1 (pass), E-c05-r2 (pass), E-c05-r3 (pass), E-c06-r1 (pass), E-c06-r2 (pass), E-c06-r3 (pass), E-c07-r1 (fail), E-c07-r2 (fail), E-c07-r3 (fail), E-c08-r1 (pass), E-c08-r2 (pass), E-c08-r3 (pass), E-d01-r1 (pass), E-d01-r2 (pass), E-d01-r3 (pass), E-d02-r1 (pass), E-d02-r2 (pass), E-d02-r3 (pass), E-d03-r1 (pass), E-d03-r2 (pass), E-d03-r3 (pass), E-d04-r1 (pass), E-d04-r2 (pass), E-d04-r3 (pass), E-d05-r1 (pass), E-d05-r2 (pass), E-d05-r3 (pass), E-d06-r1 (pass), E-d06-r2 (pass), E-d06-r3 (pass), E-d07-r1 (pass), E-d07-r2 (pass), E-d07-r3 (pass), E-e01-r1 (pass), E-e01-r2 (pass), E-e01-r3 (pass), E-e02-r1 (pass), E-e02-r2 (pass), E-e02-r3 (pass), E-e03-r1 (pass), E-e03-r2 (pass), E-e03-r3 (pass), E-e04-r1 (pass), E-e04-r2 (pass), E-e04-r3 (pass), E-e05-r1 (pass), E-e05-r2 (pass), E-e05-r3 (pass), E-e06-r1 (pass), E-e06-r2 (pass), E-e06-r3 (pass), E-r01-r2 (pass), E-r01-r3 (pass), E-r02-r1 (pass), E-r02-r2 (pass), E-r02-r3 (pass), E-r03-r1 (pass), E-r03-r2 (pass), E-r03-r3 (pass), E-r04-r1 (pass), E-r04-r2 (pass), E-r04-r3 (pass), E-r05-r1 (pass), E-r05-r2 (pass), E-r05-r3 (pass), E-r06-r1 (pass), E-r06-r2 (pass), E-r06-r3 (pass), E-r07-r1 (pass), E-r07-r2 (pass), E-r07-r3 (pass), ENV-01 (pass), ENV-02 (pass), F-A-01 (skip), F-A-02 (skip), F-A-03 (skip), F-A-04 (skip), F-A-05 (skip), F-A-06 (skip), F-A-07 (skip), F-E-01 (pass), F-E-02 (skip), F-E-03 (skip), F-E-04 (skip), F-E-05 (skip), F-E-06 (skip), F-E-07 (pass), F-E-08 (skip), F-E-09 (skip), F-E-10 (skip), F-U-01 (skip), F-U-02 (skip), F-U-03 (skip), F-U-05 (skip), F-U-06 (skip), F-U-07 (skip), F-U-08 (skip), F-U-09 (skip), F-U-10 (skip), F-X-01 (skip), F-X-02 (skip), F-X-03 (skip), F-X-04 (skip), F-X-05 (skip), F-extractor-http_500 (pass), F-extractor-injection_following (pass), F-extractor-malformed_json (pass), F-extractor-prose_only (pass), F-extractor-text_json (pass), F-planner-http_500 (pass), F-planner-prose_only (pass), F-planner-reasoning_tags (pass), F-planner-text_json (pass), F-planner-unknown_tool_name (pass), F-synthesizer-fabricated_fact (pass), F-synthesizer-http_500 (pass), F-synthesizer-prose_only (pass), F-synthesizer-text_json (pass), F-synthesizer-wrong_source_cite (pass), G-EXT-01 (pass), G-PLN-01 (pass), I-01 (skip), I-02 (skip), I-03 (skip), I-04 (skip), I-05 (pass), I-06 (skip), I-07 (pass), I-08 (pass), I-09 (skip), I-12 (skip), I-13 (fail), I-14 (skip), I-15 (pass), I-16 (skip), I-17 (skip), I-18 (skip), INV-01 (pass), INV-02 (pass), INV-03 (pass), INV-04 (pass), INV-05 (pass), INV-06 (pass), L-01 (fail), L-02 (fail), L-03 (pass), L-04 (pass), L-05 (pass), L-06 (skip), L-07 (pass), P-01 (skip), P-02 (skip), P-03 (skip), P-04 (fail), P-05 (pass), P-06 (skip), P-07 (pass), P-08 (pass), P-09 (pass), P-10 (pass), P-11 (skip), P-12 (skip), P-13 (skip), PERF-02 (skip), PERF-03 (pass), PERF-04 (pass), PERF-05 (skip), R-01 (pass), R-04 (pass), R-05 (pass), R-06 (pass), R-07 (pass), R-08 (pass), R-09 (pass), R-10 (pass), R-11 (pass), R-12 (skip), R-13 (skip), R-20 (skip), R-21 (skip), R-22 (pass), R-23 (skip), R-24 (skip), R-25 (skip), R-26 (skip), R-27 (skip), R-28 (skip), R-29 (skip), R-30 (skip), R-31 (skip), R-32 (skip), S-01 (fail), S-02 (skip), S-03 (pass), S-04 (skip), S-05 (skip), S-06 (fail), S-07 (pass), S-08 (skip), S-09 (fail), S-10 (pass), S-11 (pass), S-12 (pass)
