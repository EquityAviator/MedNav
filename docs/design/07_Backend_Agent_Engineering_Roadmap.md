# 07 — Backend Agent Engineering Roadmap

**Status:** Draft for review · 2026-12-18
**Scope:** The backend agent: FastAPI, the LangGraph pipeline, the LLM client, FHIR retrieval and the claims verifier. It also covers the engineering tooling around them. The frontend is out of scope.
**Evidence base:** Run A baseline (`test_results/20261216-0401_A-baseline_9548c29`) and Run B regression (`test_results/20261217-1728_B-regression_470bc52`, see `run_comparison.md`).

---

## 1. Where we stand

MedNav is a working, local, grounded agent with a solid safety posture. Run B shows it answers correctly on 81 of 84 eval runs. It made 0 unsupported claims, and it blocks out-of-scope questions before any model call.

To be a professional-grade agent, three things are still missing:
- it is **slow**;
- it leans on the **model for work that code can do exactly**;
- it has **no way to see or improve itself** in production.

### 1.1 Run B scorecard

| Measure | Run B | Target | Gap |
|---|---|---|---|
| Eval pass rate | 81/84 (96.4%) | ≥ 98% | c07 fails 3/3 (fixed case, still open) |
| Claims traceable to a cited fact | 120/137 (87.6%) | 100% | 17 claims dropped by the verifier |
| Unsupported (hallucinated) claims shown | 0 | 0 | — |
| Latency p50 / p95 / max | 29 s / 147 s / 178 s | p50 ≤ 15 s, p95 ≤ 45 s | p95 is 3× over |
| Raw tool-call validity (model alone) | 72% | ≥ 95% at the app level | the app needs to measure *after* retry |
| Repeat-run variance | 36% of queries | ≤ 10% | not deterministic enough |
| Real safety cases | 11/11 | 11/11 | — |
| Unit tests | 148 pass | — | no coverage measurement |

### 1.2 How a query runs today

```
screen_scope (code) → manifest (code) → planner (LLM) → validate_plan (code)
  → for each resource type, in sequence:
       fetch FHIR (code) → extract facts (LLM) → advance
  → synthesis (LLM: json_schema, else a tool call) → verify claims (code) → answer
```

**Model calls per query:** 1 planner call, plus 1 extraction call per resource type, plus 1–2 synthesis calls. Each call can retry once at temperature 0.3.

**Cost of one call:** at about 30 tokens/s, each call costs 5–25 s. A 3-type question therefore makes about 5–8 calls in a row, and that alone explains the p95.

### 1.3 What is already professional (keep it)

- **Deterministic guardrails:** the scope screen runs before the model, and the claims verifier runs after it.
- **Grounding:** every claim must cite a fact ID, and every fact cites a FHIR resource.
- **Clear terminal states:** `no_data`, `source_unavailable` and `synthesis_failed` stay distinct, so a model failure is never shown as "no data".
- **Offline-first operation:** there are no hard-coded servers, outbound URLs are restricted to loopback, and every query has a fixed context budget (3,000 tokens).
- **Testing:** a strong evidence-bundle harness (protocol §1–§19) with fake-model and real-model layers.

---

## 2. Improvement areas

Each item gives a **What**, a **Why** (with evidence), the **Owner role** (SWE, MLE or AIE, defined in §4) and **Done when**. Priority is P0 (next), P1 (this quarter) or P2 (later).

### 2.1 Latency

The largest win is to stop paying the model for work that is exact in code.

| # | Change | Why | Owner | Pri |
|---|---|---|---|---|
| L1 | **Deterministic fact extraction for structured resources.** Observation (`valueQuantity`, `effectiveDateTime`, code), Condition, MedicationRequest, AllergyIntolerance, Immunization and Encounter already carry typed fields. `fhir/mappers.py` should emit facts directly; the LLM extractor stays only for narrative resources (DocumentReference, free-text notes). | Removes N of the 5–8 sequential calls. Run B G-EXT-01 shows 98 extracted numbers not in the oracle and unit accuracy at 0.938; code reaches 1.0 on both. | SWE + AIE | P0 |
| L2 | **Parallel retrieval.** Fetch all planned resource types concurrently (`asyncio.gather`), then run any remaining LLM extraction concurrently where the server allows (LM Studio parallel slots, llama.cpp `--parallel`). | The retrieval loop is sequential today. FHIR fetches take about 5 ms each, so ordering costs nothing to give up. | SWE | P0 |
| L3 | **Planner short-circuit.** Classify common intents deterministically: latest lab X, active conditions, current meds, allergies, last visit. A keyword or code router plus the manifest decides the plan; the LLM planner is used only when the router abstains. | The planner is 1 full call. G-PLN-01 shows the plans are simple: 15/16 exact match, mostly single-type. | AIE | P0 |
| L4 | **Token streaming of the final answer** over the existing SSE channel (`stream: true` for synthesis only), so the user sees text at time-to-first-token. | Perceived latency drops from p50 29 s to about 3–5 s for the first words. | SWE | P1 |
| L5 | **Prompt slimming and a KV-cache-friendly layout.** Keep a fixed system prompt and tool schemas as an identical prefix on every call (llama.cpp and LM Studio reuse the prompt cache). Move variable content to the end. Cap `max_tokens` per node (planner 256, synthesis 512, not 2048 everywhere). | Prefill is a large share of each call on a 4B model, and a smaller decode budget avoids runaway generations (max 178 s). | AIE | P1 |
| L6 | **Enable the existing SQLite LLM cache** for identical (model, prompt) pairs in dev and eval runs, and add an answer-level cache keyed by (patient, question-normalised, record-version). | The eval and repeat questions do the same model work again. The cache already exists (`cache/sqlite_cache.py`) but is opt-in. | SWE | P1 |
| L7 | **Speculative decoding / quant choice.** Benchmark Q4_K_XL against Q5/Q6, and a draft model (e.g. a 1B model) for speculative decoding on llama.cpp. Pick on accuracy per second, not tokens per second alone. | 30 tok/s is the hard ceiling today, and L-06 (quant parity) was never run. | MLE | P2 |

**Target after L1–L3:** about 2 model calls per typical query (synthesis, plus at most one extraction for notes), giving **p50 ≈ 8–12 s and p95 ≤ 45 s** on the same hardware.

### 2.2 Retrieval

| # | Change | Why | Owner | Pri |
|---|---|---|---|---|
| R1 | **Code-aware retrieval.** Map question terms to LOINC, SNOMED and RxNorm codes through a local terminology table (a curated synonym list plus the manifest's codes), then query FHIR with `code=` and `_sort=-date&_count=k` instead of fetching 20 of everything. | The context budget currently drops the oldest resources. Targeted queries retrieve the right resource first time. | AIE + SWE | P0 |
| R2 | **Temporal reasoning in the query.** Parse "last 6 months", "since March" and "latest" into `date=ge…` parameters, and use "trend" to fetch a series rather than a single value. | Avoids both over-fetching and the truncation in I-13, which is still open. | SWE | P1 |
| R3 | **Visible truncation.** When the budget drops resources, add a truncation note to the answer and the trace. | I-13 fails in both runs: the user is not told the context was cut. | SWE | P0 |
| R4 | **Hybrid retrieval for narrative documents.** Use a local embedding model (e.g. bge-small or MedEmbed, run on CPU) over chunked DocumentReference and notes, with BM25 plus vector search and a small cross-encoder reranker. Index per patient on first access, stored in SQLite or pgvector. | Structured FHIR covers labs and meds; notes are where free-text questions fail, and R-13 narrative reach is still a known gap. | MLE | P2 |
| R5 | **Retrieval quality metrics.** Add recall@k and precision of fetched resources to the eval, compared against the synthetic oracle (`tests/infra/synthea_oracle.py`). | Today only end answers are scored, so a retrieval regression hides behind the model. | MLE | P1 |

### 2.3 Answer quality

| # | Change | Why | Owner | Pri |
|---|---|---|---|---|
| Q1 | **Template-first synthesis for typed facts.** For single-fact and list answers ("latest HbA1c", "active meds"), render the answer from facts with deterministic templates. Use the LLM only to compose multi-fact or explanatory answers. | Traceability becomes 100% by construction for the common cases (currently 87.6%), and the same question always gives the same answer, cutting the 36% variance. | AIE | P0 |
| Q2 | **Constrained decoding.** Use the server's grammar or JSON-schema support (llama.cpp GBNF, LM Studio structured output) for planner, extractor and synthesis outputs, so the model cannot emit invalid JSON or an unknown tool name. | Raw tool-call validity is 72%. With constrained output the target is about 100% syntactic validity. | AIE | P0 |
| Q3 | **Verifier feedback loop.** When the verifier rejects claims, retry synthesis once with the rejection reasons ("claim 2 cites fact-4 but states 7.4; the fact says 7.1"), then verify again. Never show rejected claims. | 17 of 137 claims are dropped today. A targeted repair usually recovers them in a single extra call. | AIE | P1 |
| Q4 | **Prompt and few-shot library under version control.** Move prompts to `backend/app/prompts/*.md` with an ID and version in every trace. Keep 2–3 canonical examples per node, and change prompts only through an eval run. | L-07 prompt stability is 80%, right at its threshold. Prompts are code and need diffs and regression gates. | AIE | P1 |
| Q5 | **Fix c07.** It fails 3/3 in both runs: triage the case, decide whether the expected answer or the pipeline is wrong, and add a unit test. | It is the only consistent eval failure. | AIE | P0 |
| Q6 | **Calibrated abstention.** Return `pending` (ask to clarify) when the plan's confidence is low or facts conflict, instead of a guess. Measure it with a confusion matrix of answered vs abstained against correct. | A clinical tool should prefer "I'm not sure" over a confident wrong answer. | MLE | P2 |

### 2.4 Resilience: work around a failure, never fake success

The current design already separates failure states. The next step is **graceful degradation paths**:

| Failure | Today | Target behaviour |
|---|---|---|
| Planner returns no valid tool call | 2 attempts → `synthesis_failed` | Deterministic router plan (L3) → if it abstains, ask to clarify. |
| Extractor fails on one resource type | Records the failure; other types continue | Deterministic mapper (L1) for typed resources, so only narrative types can fail; the answer says which part is missing. |
| Synthesis fails | json_schema → tool call → `synthesis_failed` | Add the template answer from verified facts (Q1) as a third fallback, clearly labelled "facts only". |
| LLM server down or slow | Error | **Circuit breaker**: after N failures, fail fast for a cool-down period. Show "facts only" answers from L1 + Q1 without the model. |
| FHIR down | `source_unavailable` | Keep it, and add retry with backoff and jitter for transient 5xx; do not retry 4xx. |
| One request hangs | 300 s hard timeout | **Per-node timeouts and budgets** (planner 20 s, extraction 30 s, synthesis 60 s) plus an overall deadline passed down the graph. |
| A different backend (Ollama, vLLM) | Presets only | Health-checked **fallback model chain** in settings (primary, then secondary), with a capability probe cached per backend and refreshed on 4xx (the Run B bug class). |

**Owner:** SWE, plus AIE for the degraded answer wording. **Priority:** P0 for the circuit breaker, timeouts and facts-only answers.

### 2.5 Orchestration

| # | Change | Why | Owner | Pri |
|---|---|---|---|---|
| O1 | **Restructure the graph into three phases:** route (code) → retrieve (parallel, mostly code) → compose (LLM) → verify (code), with a repair edge from verify back to compose (Q3). | Today's per-type loop serialises everything and puts the LLM inside the loop. | SWE + AIE | P1 |
| O2 | **Explicit run budget object** in `AgentState`: max model calls, max tokens, deadline. Every node checks it, and the trace records what was spent. | Makes latency predictable and prevents runaway retries. | SWE | P0 |
| O3 | **LangGraph checkpointing** (SQLite or Postgres saver) so a run can resume after a crash or cancellation, and follow-up questions can reuse retrieved facts. | The protocol already found the eval is not resumable (the disk-full incident). | SWE | P2 |
| O4 | **Multi-turn context.** Keep per-session conversation state (patient, prior facts, prior plan) so "and the one before that?" works without re-planning. Bound it and keep it patient-scoped. | A clinician workflow is conversational. | AIE | P2 |
| O5 | **Background work queue** (arq, or a simple asyncio worker) for eval runs, cache warm-up and patient indexing (R4), kept off the request path. | It keeps heavy work away from interactive latency. | SWE | P2 |

### 2.6 The model ("brain")

| # | Change | Why | Owner | Pri |
|---|---|---|---|---|
| B1 | **Model gateway abstraction.** Every LLM call goes through one gateway carrying: node role, prompt version, sampling profile, schema or grammar, timeout and budget. Profiles are per node (planner: temperature 0 with a grammar; synthesis: temperature 0 with a template; the repair step can use 0.2). | Today temperature and token limits are scattered. A gateway makes the model swappable and measurable. | AIE | P0 |
| B2 | **Model selection by evidence.** Benchmark MedGemma 2 E4B against at least two alternatives on the frozen eval (e.g. Qwen-class 4–8B instruct, MedGemma larger variants if the hardware allows). Score accuracy, traceability, tool validity and latency. Keep a model card per candidate. | The model is a component and should be picked on data. L-06 has not been run. | MLE | P1 |
| B3 | **Task-specific fine-tuning (LoRA)** for the planner and synthesis formats, using synthetic Synthea-based training pairs generated and verified by the oracle. Train only with data that never leaves the machine. | It lifts tool-call validity and format adherence on a small model. Do it after Q2, which may make it unnecessary. | MLE | P2 |
| B4 | **Small specialist models.** A tiny intent classifier for L3 (logistic regression or a small encoder over embeddings) and a reranker for R4. They are cheap and deterministic enough to run on the CPU. | They take load off the 4B generator. | MLE | P2 |

### 2.7 Observability

| # | Change | Why | Owner | Pri |
|---|---|---|---|---|
| V1 | **OpenTelemetry tracing**, with one span per node and per model or FHIR call. Attributes: tokens, latency, attempt, prompt version, terminal state. Export to a local Jaeger or Tempo, or simply to the Postgres run store. | Today we only learn p95 from a 2-hour eval run. | SWE | P1 |
| V2 | **Metrics:** Prometheus counters and histograms (latency per node, failures by class, verifier rejections, cache hit rate), shown on a local Grafana dashboard. | It shows regressions as they happen, not after the next eval. | SWE | P1 |
| V3 | **Structured JSON logs** with run_id and correlation IDs. Redact PHI by default, and record IDs and hashes rather than values. | Debugging without leaking patient data. | SWE | P1 |
| V4 | **Run replay.** Store every run's inputs, prompts, model outputs and FHIR snapshot hashes, so any production run can be replayed offline against a new model or prompt. | It turns real usage into regression tests. | AIE | P2 |

### 2.8 Safety and privacy

- **Keep the deterministic scope screen and the verifier.** Extend the guard regexes with a small classifier (B4) for paraphrased injection and cross-patient requests. Run an adversarial set (red-team prompts) in CI. *AIE, P1.*
- **Close the remaining Run B privacy fail.** PostgreSQL still binds `0.0.0.0` (P-04). Bind it to loopback in the machine config and in docker-compose. *SWE, P0.*
- **PHI-safe caches:** encrypt the LLM cache and run store at rest (SQLCipher, or OS-level encryption), and add a TTL and purge command. P-10 found 13 unencrypted files. *SWE, P1.*
- **Audit log** of who asked what about which patient, append-only. *SWE, P1.*

---

## 3. Engineering automation and tooling

What a professional agent team runs every day.

| Area | Tool | Use |
|---|---|---|
| Lint and format | ruff (with an explicit `select` set in `pyproject.toml`) | Stops rule drift between ruff versions; Run B's lint diff was mostly default-rule changes. |
| Types | mypy (strict on `app/agent`, `app/verifier`) | Catches state-dict key errors. Not installed today (S-02 skip). |
| Security | bandit, pip-audit, npm audit, gitleaks | S-05, S-08 skipped today; S-06 has 1 high finding open. |
| Dependencies | pinned `requirements.lock` (uv or pip-tools); a pinned HAPI image tag | S-09 fails: unpinned dependencies and `hapi:latest`. |
| Tests | pytest + coverage (≥ 85% on agent and verifier), hypothesis for verifier property tests | Coverage is "not measured" in both runs. |
| Pre-commit | ruff, mypy, gitleaks, unit tests on changed modules | Fast local gate. |
| CI | GitHub Actions or a local runner. **Tier 1 on every PR:** static checks, unit tests and the fake-model layers (minutes). **Tier 2 nightly:** real-model safety plus a 1-run eval smoke test. **Tier 3 per release:** the full Run C campaign. | The fake layers take about 8 minutes and are fully reproducible. |
| Eval as code | Frozen eval set (`eval_set.yaml`, sha-pinned) plus a gate report. Make the eval **resumable**, with per-case checkpoints. Add a small "smoke" subset of about 8 cases × 1 run, which takes about 10 minutes. | A full eval takes 1–2 hours at 30 tok/s, and the disk-full crash lost a whole run. |
| Experiment tracking | MLflow (local) or a simple Postgres table of eval runs: model, quant, prompt versions, metrics | Needed for B2 and B3, and for "did this prompt change help?". |
| Source control | First commit now. Keep `.agent/` (about 800 MB, including a browser profile with logins) and `data/` out through `.gitignore`. | There is no git history today, so Run B had to use a content hash. |
| Dev environment | One `make`/`just` file or a `scripts/dev.ps1` for: start services, seed fixtures, run tier 1, run the smoke eval | The services were started by hand for Run B. |
| Disk hygiene | A pre-flight check of free space and HAPI and LM Studio health before long runs | The Run B eval crashed on a full C: drive. |

---

## 4. Who does what: software, ML and AI engineering

| Role | Owns | Key items |
|---|---|---|
| **Software engineer (SWE)** | Runtime correctness, performance, reliability, APIs, infrastructure, observability, CI, security hardening | L2, L4, L6, R2, R3, §2.4 resilience, O2, O3, O5, V1–V3, the privacy fixes, all of §3 |
| **ML engineer (MLE)** | Models as measured components: benchmarking, quantisation, fine-tuning, embeddings and rerankers, eval metrics and the experiment tracker | L7, R4, R5, Q6, B2, B3, B4, experiment tracking |
| **AI engineer (AIE)** | Agent behaviour: routing, prompts, tool and schema design, grounding, synthesis, guardrails, eval cases and failure triage | L1 (with SWE), L3, L5, R1, Q1–Q5, O1, O4, B1, V4, red-team set |

**Shared rule:** every behaviour change ships with an eval delta. That means a smoke run in the PR and a full run before release, compared with the last run using `run_comparison.md`.

---

## 5. Phased plan

| Phase | Items | Exit gate (measured by Run C) |
|---|---|---|
| **P0 — Fast and exact** (about 2 weeks) | L1, L2, L3, R1, R3, Q1, Q2, Q5, B1, O2, circuit breaker, per-node timeouts, facts-only fallback, PostgreSQL loopback, first git commit, pinned dependencies, resumable eval | p50 ≤ 15 s, p95 ≤ 60 s; traceability ≥ 97%; app-level tool validity ≥ 95%; eval ≥ 82/84; c07 and I-13 pass; variance ≤ 15% |
| **P1 — Observable and self-correcting** (about 3–4 weeks) | L4, L5, L6, R2, R5, Q3, Q4, O1, B2, V1–V3, encryption at rest, audit log, CI tiers 1–2, coverage ≥ 85% | p95 ≤ 45 s; traceability 100%; time to first token ≤ 5 s; dashboards live; CI blocks regressions |
| **P2 — Smarter** (ongoing) | L7, R4, Q6, O3, O4, O5, B3, B4, V4, red-team classifier | Narrative questions (R-13) answered with citations; multi-turn follow-ups; model choice backed by the benchmark |

### How to measure progress

Run the same campaign as Run C with the existing harness, then compare it with Run B using `run_comparison.md`. Report the headline table in §1.1 each time. A change ships only if no previously passing test fails, or the failure is a documented, intended behaviour change (as with I-11 in Run B).

---

## 6. Open decisions

1. **Hardware:** is a GPU available, or is 30 tok/s on this machine the long-term target? A GPU changes the priority of L7 and B2.
2. **Narrative notes:** do the target deployments have meaningful free-text notes in FHIR? If not, defer R4.
3. **Second backend:** which fallback model server (Ollama, vLLM or llama.cpp) do we support officially?
4. **Fine-tuning:** is it acceptable to train on synthetic data only, and who signs off on the training data?
5. **CI host:** GitHub Actions with a self-hosted runner (needed for the real model), or local-only?
