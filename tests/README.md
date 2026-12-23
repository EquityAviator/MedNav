# Tests and evaluation data

Backend unit tests are in `backend/tests/`. This folder holds evaluation data and the tools that run it.

| File | Purpose |
|---|---|
| `eval_set.yaml` | Frozen evaluation: 30 questions, 4 personas. Do not edit |
| `hybrid_eval_set.yaml` | 12 questions for the hybrid answers |
| `checker_attack_set.yaml`, `checker_attack_set_2.yaml` | True and false claims for the claim checker |
| `ablation_set.json` | 252 questions with answers computed from the raw records, not by the app |
| `fixtures/synthea/` | Eight small patients, `pat-001` to `pat-008` |
| `fixtures_rich/` | 20 Synthea patients with long histories, `syn-01` to `syn-20` |
| `infra/` | Loaders, runners and graders |

All patients are synthetic.
