# Test results

Summaries of the measured runs. The raw per-query logs (about 5,000 files) are kept locally and are not in the repository.

| Folder | What it is |
|---|---|
| `20261216-0401_A-baseline_9548c29` | Run A: first full campaign, real MedGemma. Frozen evaluation 80/84 |
| `20261217-1728_B-regression_470bc52` | Run B: after the first fixes. 81/84 |
| `20261218-0208_C-p0_bb6f02b` | Run C: router and code-read facts. 84/84 |
| `20261218-*` (other) | Short checks between runs, on a subset of questions |
| `20261219-h1_hybrid` | Hybrid answers: code draft, MedGemma answer, checker |
| `20261223-checker` | Rebuilt claim checker. Frozen evaluation 84/84, hybrid set 10/12 |

- `08_eval/metrics.json` and `gate_report.md`: frozen evaluation, 28 questions × 3 repeats = 84 runs.
- A "0 % hallucination" figure in these files is a weak word match by the test harness, not proof that answers are always true.
- Commit ids in folder names and documents refer to the private history before publication, so they do not match this repository.
