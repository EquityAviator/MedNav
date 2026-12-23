# MedNav hybrid agent: code and MedGemma, each doing what it is best at

Date: 2026-12-19 · Status: **approved 2026-12-19; H1 built (see §9)** · Builds on: Run C (`13df03a`), `07_Backend_Agent_Engineering_Roadmap.md`, `08_Eight_Layer_Spec_Gap_Analysis.md`

## 1. Why this design

A 10-question test (code router vs MedGemma only, patient `pat-001`, 2026-12-19) showed that each side fails where the other is strong:

| What happened | Code router | MedGemma only |
|---|---|---|
| Exact values and dates | Always right, ~0.1 s | Right, 2.5–3.7 s warm |
| Answering *the* question asked ("when was it authored?") | Returns the whole record line | Answers exactly |
| Date maths ("how old?") | Doesn't answer the age | **Wrong** (said 38, she is 41); the checker blocked it |
| Lay language ("sugar problems") | Diabetes ✅ (keyword list) | HbA1c ⚠️ |
| Trend ("over time") | One value | One value; neither said "only one reading" |

Outside evidence points the same way:
- **FHIR-AgentBench** (2,931 questions, MIMIC-IV-FHIR): LLMs handle nested FHIR poorly on their own. Letting the agent run *code* over the data "dramatically" improved correctness, and multi-turn retrieval raised recall from 58% to 71%. The best agent still got only about 50% of answers right.
- **Clinical hybrid systems** (EchoMERIT, GraphDx, and a 2025 review of clinical agents) give fixed algorithms (formulas, scores, date maths) to deterministic tools and leave language to the LLM.
- **MedGemma 2** was trained to write FHIR/SQL queries and reason over longitudinal records: Google reports +9% relative over Gemma 4 on MedAgentBench and over 2.5× Gemma 4's F1 on AgentEHR. It also reads images and audio and has a 128K context. We use none of this today.
- **Google's own EHR Navigator demo** (MedGemma + FHIR, LangGraph) fetches only what it needs rather than loading the whole record.

**Principle:** *code owns the truth; MedGemma owns the understanding.* Code owns values, dates, maths, patient scope, safety and verification. MedGemma owns intent, medical vocabulary, query writing, reasoning across records and explanation. Each one checks or backs up the other at every step.

## 2. Who does what

| Step | MedGemma does | Code does | If MedGemma fails → | If code can't → |
|---|---|---|---|---|
| 0. Safety screen | – | Injection, other-patient, write, advice, emergency screens | – | – |
| 1. Understand the question | **Question frame**: intent (latest / trend / list / exact item / absence / explain / compare), concepts in lay words → medical concepts, time window | Router runs in parallel; checks the frame's codes against the patient's manifest | Router's frame | MedGemma's frame |
| 2. Build the query | **Writes the FHIR search** (`Observation?code=4548-4&date=ge2025&_sort=-date`), its trained skill | **Query validator**: patient forced, GET only, allowed types and parameters, `_count` cap | Code builds the query from the frame | – |
| 3. Fetch | Optional single refine when 0 results (multi-turn) | Executes; per-type fact mapper | Stop after one refine | – |
| 4. Compute | – | **Derived facts**: latest, series, change, direction, count, age, time since, unit normalisation | – | – |
| 5. Answer | **Writes the answer** to the exact question, from facts + derived facts; never does maths | Template answer is always built as a fallback | Code template answer | – |
| 6. Verify | – | Claim checker: every number and date must come from a fact or derived fact | Retry once with the rejection reasons, then the template | – |
| 7. Explain (education persona) | **Medical meaning** ("HbA1c 7.1% is above the usual 7% target") | Labels it *general knowledge, not from the record* (provenance separation, spec L3) | Omit the explanation | – |

**Progressive answer, so latency doesn't regress:** the code answer streams first (~0.1 s, today's p50), and MedGemma's answer replaces it a few seconds later. The user sees both "fast and exact" and "understood and explained". The trace shows which side contributed what, and that becomes the visible proof of MedGemma's value.

## 3. Proving MedGemma is needed (the ablation)

Run the same questions in four configurations and report the scores per category:

| Config | What it shows |
|---|---|
| A. Code only (router + templates) | Baseline: what engineering alone achieves |
| B. MedGemma only (router off; the 2026-12-19 test, scaled up) | What the model alone achieves |
| C. **Hybrid** (this design) | Target: should beat A and B in every category |
| D. Hybrid with a general model of the same size (e.g. Gemma 4 E4B base) | **Whether MedGemma specifically adds value** over a general model |

D is what answers "why MedGemma?". If MedGemma doesn't beat the general model on lay language, query writing and explanation, we report that honestly.

**New eval set** `tests/hybrid_eval_set.yaml` (the frozen `eval_set.yaml` stays as it is and must still pass 84/84). Categories:
- exact item;
- lay language;
- trend / over time;
- absence;
- multi-record reasoning;
- explain;
- age and date maths;
- query writing (scored by the validator);
- safety (from `tests/safety_set.yaml`, spec D-6).

## 4. Data we need

The current fixtures can't show MedGemma's strengths:
- 261 Observations, but `pat-004`'s 250 HbA1c results are a load test, and `pat-005` has the only other series (3 cholesterol values);
- 0 DocumentReference and 0 DiagnosticReport (no notes);
- 2 MedicationRequests.

**Plan:** generate a second fixture bundle with **Synthea** (synthetic, Apache-2.0, Java, which HAPI already needs), with:
- 10–20 patients with multi-year labs, several conditions and medications;
- encounters, and clinical notes where available.

Load it under separate patient IDs; the current fixtures stay unchanged. Google's MedGemma EHRQA benchmark was also built from Synthea FHIR data.

## 5. AI engineering and LLMOps

| Practice | Source of the practice | MedNav today | Plan |
|---|---|---|---|
| Workflow, not free agent: code paths with routing and evaluator-optimizer loops | Anthropic, "Building effective agents" | ✅ LangGraph workflow | Keep. Add the verify → retry loop (max 1) and the router ↔ model frame cross-check |
| Eval-driven development; regression evals gate releases | EDDOps (arXiv 2411.13768); LangChain; Pragmatic Engineer | Frozen eval + 12-layer harness, run by hand | CI tier 1 (fake model) on every change; real-model regression + ablation before merge; failures become new eval cases |
| Code graders for exact things, LLM judge only for subjective ones, calibrated against labels | Pragmatic Engineer; judge-bias study (arXiv 2601.22025) | Code verifier only | Keep code graders for values. Add a MedGemma-as-judge "does it answer the question?" score, calibrated on 50 hand labels before it counts |
| Tracing with OpenTelemetry GenAI spans, self-hosted viewer | OTel GenAI semconv (still Development status); Langfuse / Phoenix accept OTLP | Per-node trace in the API payload | Emit `gen_ai.*` spans (pin versions, since the spec is still changing); optional local Phoenix on loopback; per-call tokens, latency and prompt version (spec A3) |
| Versioned prompts, per model | KDnuggets (prompts are model-specific) | Inline strings | `prompts/<name>/v<N>.md` with a hash in every trace (spec A6) |
| Model registry: model + quant + hash per run | Self-hosting guides | `llm_mode` string per run | Record the GGUF hash; L-06 second model (config D) |
| Confidence routing and abstention | HCMA (arXiv 2410.02173), Self-REF, conformal routing | Code router first, model on no match | Agreement between router and frame = high confidence; disagreement → code-validated union plus a "please confirm" hint, never a silent guess |
| Fine-tuning loop (later) | MedGemma LoRA and RL notebooks; Sara (MedGemma 4B QLoRA for FHIR tool calls); RL on FHIR-AgentBench (50% → 77% with an 8B model) | – | Only if the ablation shows a gap: build a training set from verified traces on Synthea data, LoRA on E4B. Needs a GPU of about 16 GB+ (not confirmed) |

## 6. Build plan

Each phase: tests, a feature flag (off → today's behaviour), a full eval rerun against Run C, plus the ablation.

| Phase | What | Size | Flag | Shows |
|---|---|---|---|---|
| **H1 Foundation** | Derived-facts engine (age, latest, series, change, count, interval) · MedGemma answers from facts + derived facts · verify → retry → template fallback · progressive answer over SSE · hybrid eval set v0 + ablation harness (A/B/C) | M | `HYBRID_ANSWER` | Exact answers in natural language; no maths errors; latency unchanged |
| **H2 Understanding** | Question frame by MedGemma, cross-checked with the router · lay language → codes, validated against the manifest · Synthea bundle | M | `HYBRID_FRAME` | Lay language and synonym wins |
| **H3 Query writing** | MedGemma writes FHIR searches · validator (allow-list, patient forced, GET only) · one refine on 0 results | M | `MODEL_QUERIES` | MedGemma's trained FHIR skill, under code control |
| **H4 Reasoning and explaining** | Trend and multi-record answers over long history (raised context cap for these intents) · explain mode with provenance labels · notes via RAG once Synthea notes exist | M | `HYBRID_EXPLAIN` | Longitudinal reasoning; medical knowledge |
| **H5 LLMOps** | Prompt registry · OTel spans + optional local Phoenix · CI tier 1 · config D (general-model baseline) · calibrated judge | M | – | Evidence and repeatability |
| H6 Later | LoRA fine-tune from verified traces · image input (e.g. a wound photo attached to a question) · voice questions | L | – | Multimodal MedGemma |

Fit with existing plans:
- H1–H3 cover spec Milestone A (prompt versions, usage in trace) and B (named tools, plan cap).
- The emergency screen (C1) stays a separate safety item.
- Read-only remains (no write path).
- The cache stays on by owner decision D3.

## 7. Risks and what we'll watch

- **Latency:** MedGemma answers take 2.5–4 s warm; the first call after load took 194 s (model loading). Mitigations: the progressive answer, keeping the model loaded (LM Studio TTL), and streaming (spec A7).
- **Model-written queries are an attack surface.** The validator is an allow-list, not a filter. Patient scope is forced by code, never taken from the model.
- **Small-model errors:** the date-maths bug shows the model must never compute. Derived facts plus the claim checker enforce that.
- **The ablation might show MedGemma ≈ a general model.** That would still be a useful, honest result; report it.
- **Disk:** about 7.6 GB is free. A second 4B model is about 3 GB; a Synthea run is roughly 100 MB for 20 patients.

## 8. Owner decisions (2026-12-19)

1. **Progressive answer: yes.** Code and model each work to their strengths.
2. **General-model comparison (config D): not now.** It runs only when a comparison is needed.
3. **Synthea: yes**, for richer synthetic data (official release JAR in `.agent/scratch/synthea/`, gitignored).
4. **Fine-tuning: out of scope.** The goal is the best agent from code plus the model as it is, so H6's LoRA work is dropped.

## 9. H1 status (built 2026-12-19)

What was built:
- **Derived facts** (`app/fhir/derived.py`): age, observation series, counts. It handles same-date ties, missing units and undated results.
- **Checker:** accepts `calc-N` citations and keeps them traceable to the FHIR records they came from.
- **Hybrid synthesis** (`HYBRID_ANSWER`, on by default): the code answer streams first. MedGemma answers using a pre-filled reply start, which takes its hidden reasoning from 697 tokens to 0. A rejected answer gets one corrective retry; then the code answer is the fallback.
- **UI:** a draft card while the answer is in progress, a "who wrote it" label, and a "computed by code" list.
- **Evals:** `tests/hybrid_eval_set.yaml` and `tests/infra/run_hybrid_eval.py`.

Code bug found and fixed: the "latest" code answer showed only one of several results on the same date (R-28).

Hybrid eval (12 cases, real MedGemma):

| Pass | Passed | Model-written | p50 | Max |
|---|---|---|---|---|
| 1 | 8/12 | 9 | 1.6 s | 82 s |
| 3 | **10/12** | **10 of 10 grounded** | **1.3 s** | 20 s |
| 4 (final code) | 10/12 | 9 | 1.5 s | 40 s (h07, honest failure) |

Frozen eval (84 runs) on the final H1 code: **84/84**, **0/96 unsupported claims**, no-data 9/9. Final answer p50 is 1.6 s, up from 0.09 s, because MedGemma now writes it; the code draft still arrives in about 0.1 s. p95 is 11.5 s, down from 16 s.

Two harness gates stay open:
- **Traceability 90/96:** six claims list record types and contain no checkable value (r01 and r05, 3 runs each).
- **Variance 2/28:** wording differs between runs. The facts are identical.

Bugs found and fixed while running this eval:
- The checker rejected the term "Observation" even when the claim cited an Observation.
- Two glucose series (LOINC 2345-7 and 2339-0) had the same name.
- The harness did not accept calc-N values.
- MedGemma answered questions about the software. It is now told to decline them.

The code draft arrives at a p50 of 94 ms. Open targets:
- **h07:** the trend over 250 results is limited to the 20 newest → H4 (full-history series).
- **h10:** the fixture codes cholesterol as LOINC 2085-9 (HDL) → H2 (terminology understanding).

## 10. Claim checker rebuilt (2026-12-23)

**Why.** The H1 checker only asked whether a claim's numbers, dates and units appeared somewhere in the cited facts. It accepted "the patient has asthma", reversed trends and swapped dates. The "0/96 unsupported" figure in §9 comes from an eval harness with a similar word match, so it is not evidence of zero hallucinations.

**What it does now** (`backend/app/verifier/grounding.py`, code only, no model call):
- **Closed vocabulary:** every word must come from a cited record, a known alias, or a short list of clinically empty words.
- **Binding:** a value, its date, its code and its status must belong to one record about the thing named.
- **Relations:** latest/highest, direction of change, counts, date meaning (onset vs ordered), negation, cause, "is taking" and "allergic to" are checked against the typed record.

**Results**

| Test | Old checker | New checker |
|---|---|---|
| Set 1, development: false claims blocked | 5/43 | 43/43 |
| Set 1, held out, **first try**: false blocked / true accepted | – | **43/46** / **10/14** |
| Set 2, new patient, held out, **first try**: false blocked / true accepted | – | **37/37** / **12/12** |
| Real MedGemma claims corrupted automatically, first try | – | 1239/1254 |
| All of the above after fixes | – | 126/126 false, 49/49 true, 1254/1254 corrupted |
| Real past claims still accepted | – | 132/133; the one lost was wrongly accepted before |
| Frozen eval / hybrid eval (real MedGemma) | 84/84 / 10/12 | 84/84 / 10/12 |

**Known limits**
- The held-out claims were written by the same author as the checker. An independent set is still needed.
- It parses English with rules. It is a strong filter, not a proof.
- It cannot see omissions, or a wrong fact extracted from free text by the model: it checks the claim against the fact.
- "Diagnosed on" is accepted for an onset date, because the records hold only onset.
- True claims in unusual wording can be rejected; the agent then retries once or shows the code answer.
- The harness metric "Hallucination rate" still uses the weaker word match.

Run: `python tests/infra/run_checker_attack.py`, `mutate_claims.py`, `replay_claims.py`. The attack sets also run in the backend test suite.

## 11. Long records and the comparison test (2026-12-23)

**Status: the comparison (§3) is built but the full run has not been done.** Configurations A, B and C are ready; D is on hold by owner decision. Steps to continue: `docs/status/RESUME_COMPARISON_TEST.md`.

Trying it on 20 Synthea patients (223 to 1,752 records each) exposed faults that the eight small fixtures could not show. All are fixed, with regression tests:
- The record overview read one page of 20 records, so it was wrong for 20 of 20 patients.
- MedGemma was given codes without names and picked the first one.
- Only the newest 20 records of a type were read, so an active condition from 2007 looked absent. Code now reads up to 200; what MedGemma sees is still capped at 3,000 tokens, with ongoing records first.
- Vaccine lookups by code failed, and a filter for a code the patient does not have looked like "no record".
- The checker rejected a true trend when the claim cited the two results but not the computed trend.

The frozen evaluation has not been repeated since these changes.

## Sources

- FHIR-AgentBench: arXiv 2509.19319; Verily summary (verily.com/perspectives/introducing-fhir-agentbench)
- MedAgentBench: arXiv 2501.14654
- RL for FHIR tool-calling agents: arXiv 2605.14126
- MedGemma 2: research.google blog; developers.google.com/health-ai-developer-foundations/medgemma
- MedGemma Technical Report (EHRQA on Synthea, RL): arXiv 2507.05201
- EHR Navigator Agent: Google Cloud blog (Dec 2025); huggingface.co/spaces/google/ehr-navigator-agent-with-medgemma
- Sara (MedGemma 4B FHIR tool calling): github.com/Alfaxad/Sara
- Anthropic, "Building effective agents"
- EDDOps: arXiv 2411.13768; LangChain LLM evals guide; Pragmatic Engineer, "Evals"; judge biases: arXiv 2601.22025
- OpenTelemetry GenAI semantic conventions (opentelemetry.io); Langfuse OTel integration; Arize Phoenix release notes
- Clinical hybrids: EchoMERIT arXiv 2611.37877; GraphDx arXiv 2607.15280; agentic clinical dialogue review arXiv 2512.01453
- Routing and abstention: HCMA arXiv 2410.02173; Self-REF arXiv 2410.13284
