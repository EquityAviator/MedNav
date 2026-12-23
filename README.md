# MedNav

**Ask a question about a patient record in plain language and get a short answer with its sources, all on your own computer.**

MedNav is a local agent for electronic health records (FHIR R4). Code reads the record, does the maths and checks every sentence. Google's MedGemma, running locally in LM Studio, understands the question and writes the answer.

> **Research prototype on synthetic data. Not a medical device, not for clinical use, not medical advice.**

## Why a hybrid

A small medical language model understands questions well but gets dates and sums wrong. In our tests MedGemma called a 41-year-old patient 38. Plain code is exact, but it does not know that "thinning bones" means osteoporosis. MedNav gives each side the work it is good at.

| Code owns the truth | MedGemma owns the understanding |
|---|---|
| Reading values, dates, codes and status from FHIR | What the question is asking for |
| Ages, trends, counts, highest and lowest | Everyday words mapped to medical terms |
| Patient scope and safety limits | Choosing which records are relevant |
| Checking each sentence before it is shown | Writing the answer |

## How a question is answered

```mermaid
flowchart TD
    Q[Question] --> M[Overview of the patient's records]
    M --> S{Safety and scope check}
    S -- other patient, write request, treatment advice --> C[Explain the limit]
    S -- allowed --> R{Does the code router know this question?}
    R -- yes --> P[Retrieval plan]
    R -- no --> G1[MedGemma plans from the record overview]
    G1 --> P
    P --> F[Fetch from FHIR and read facts in code]
    F --> D[Compute age, trend, counts in code]
    D --> A[Quick code answer, when there is one]
    D --> G2[MedGemma writes the answer with citations]
    G2 --> V{Claim checker}
    V -- supported --> O[Answer with sources]
    V -- all rejected --> G3[One retry with the reasons]
    G3 --> V2{Claim checker}
    V2 -- supported --> O
    V2 -- rejected --> B[Code answer, or an honest failure message]
```

- **Claim checker:** plain code, no model call. Every word must come from a cited record, a known synonym or a short neutral list. A value, its date, its code and its status must belong to the same record.
- **Four separate endings:** "no matching records", "FHIR server unavailable", "could not write a verified answer" and "please narrow the question" are never mixed up.
- **Read-only:** MedNav never writes to the patient record.
- **Local by default:** all services listen on `127.0.0.1`. Model and FHIR addresses outside your computer are blocked unless you turn that on.

## What has been measured

The two evaluation rows used real MedGemma 2 E4B (4-bit) in LM Studio on one PC. The other rows test the code alone.

| Check | Result | When |
|---|---|---|
| Backend tests | 414 passed | current code |
| Claim checker, hand-written attacks | 126/126 false claims blocked, 49/49 true claims kept | current code |
| Same checker on unseen claims, first try | 80/83 false blocked, 22/26 true kept | 2026-12-23 |
| Real answers corrupted automatically | 2,887 of 2,906 blocked | 2026-12-23 |
| Frozen evaluation, 28 questions × 3 runs | 84/84, median 1.7 s | 2026-12-23, before the latest retrieval changes |
| Hybrid question set | 10/12 | 2026-12-23, before the latest retrieval changes |

**Please read these with care**

- The attack claims, the questions and the checker have the same author. An independent test set is still needed.
- The checker parses English with rules. It is a strong filter, not a proof.
- **Not measured yet:** code only vs MedGemma only vs hybrid. The test is built (252 questions, 20 synthetic patients) but the full run has not been done, so there is no evidence here yet that the hybrid wins. See [the test status](docs/status/RESUME_COMPARISON_TEST.md).

Summaries of past runs are in [`test_results/`](test_results/README.md).

## Known gaps

- The router sometimes takes a question it only half understands. "Latest HbA1c and latest LDL" fetches only HbA1c.
- Age at a past event ("how old when diagnosed?") is not computed.
- A question about mixed lab results reads only the newest 20.
- Facts that MedGemma extracts from free text are not checked against the original text, only answers against the extracted facts.
- There is no login and there are no user roles. Run it only on your own computer.

## Run it

**You need:** Python 3.11+, Node 22+, LM Studio (or another OpenAI-compatible server) with MedGemma 2 E4B, and a local HAPI FHIR R4 server through Docker or Maven. PostgreSQL is optional (tested with 18) and only stores run history.

Commands are for Windows, run from the project folder.

**1. Configure**

```powershell
Copy-Item .env.example .env
```

In `.env`, set `LLM_MODEL=medgemma-2-e4b-it`, and set `FHIR_BASE_URL` if HAPI is not on port 8080. Values saved later in the app's Settings replace the ones in `.env`.

**2. Install**

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
npm --prefix frontend install
npm --prefix frontend run build
```

**3. Start the FHIR server**

With Docker (the setup file is included, but we have only run the Maven way below):

```powershell
docker compose up -d hapi-fhir
```

Without Docker, install JDK 17+ and Maven, then clone [hapi-fhir-jpaserver-starter](https://github.com/hapifhir/hapi-fhir-jpaserver-starter) and run it on port 8082:

```powershell
mvn -DskipTests spring-boot:run "-Dspring-boot.run.arguments=--server.port=8082 --server.address=127.0.0.1"
```

That version keeps data in memory only, so load the patients again after each restart.

**4. Load synthetic patients**

```powershell
backend/.venv/Scripts/python.exe tests/infra/load_fixtures.py --base-url http://127.0.0.1:8080/fhir
backend/.venv/Scripts/python.exe tests/infra/import_synthea.py load --base-url http://127.0.0.1:8080/fhir
```

The first command loads eight small patients, the second loads 20 patients with about 11,000 records.

**5. Start the app**

```powershell
.\scripts\start_mednav.ps1 -Start
```

Open <http://127.0.0.1:3000>, test both connections in Settings, pick a patient and ask a question.

| Service | Address |
|---|---|
| Web app | `http://127.0.0.1:3000` |
| API and docs | `http://127.0.0.1:8000/docs` |
| HAPI FHIR | `http://127.0.0.1:8080/fhir` |
| LM Studio | `http://127.0.0.1:1234/v1` |
| PostgreSQL (optional) | `127.0.0.1:5432`, database `mednav` |

## Test it

```powershell
cd backend
./.venv/Scripts/python.exe -m pytest -q
```

From the project folder:

```powershell
backend/.venv/Scripts/python.exe tests/infra/run_checker_attack.py
backend/.venv/Scripts/python.exe scripts/run_eval.py
npm --prefix frontend run typecheck
```

`run_eval.py` needs the whole system running, with MedGemma loaded.

## Project layout

```
backend/app/
  agent/       LangGraph workflow, code router, safety screen, model calls
  fhir/        FHIR client, record-to-fact reader, computed facts
  verifier/    claim checker
  tools/       patient overview, record retrieval, context limit
  llm/         client for OpenAI-compatible servers
  api/         REST and live event stream
backend/tests/ backend test suite
frontend/      Next.js web app
scripts/       start, seed, evaluate, offline check
tests/         evaluation sets, synthetic patients, test tools (infra/)
test_results/  summaries of measured runs
docs/          design, decisions, testing, status
```

## Documents

| Topic | File |
|---|---|
| Hybrid design and claim checker | [docs/design/09](docs/design/09_Hybrid_MedGemma_Agent_Design.md) |
| Architecture | [docs/design/02](docs/design/02_Architecture_Design_Document.md) |
| Requirements | [docs/design/01](docs/design/01_Software_Requirements_Specification.md) |
| Backend roadmap | [docs/design/07](docs/design/07_Backend_Agent_Engineering_Roadmap.md) |
| Testing protocol | [docs/testing](docs/testing/MedNav_Testing_and_Validation_Protocol.md) |
| Decision records | [docs/adr](docs/adr/) |
| What comes next | [docs/status/RESUME_COMPARISON_TEST.md](docs/status/RESUME_COMPARISON_TEST.md) |

## Troubleshooting

| Problem | What to do |
|---|---|
| Patient list is empty | Load the patients again (step 4) and check the FHIR address in Settings |
| First answer is slow or fails | LM Studio is still loading the model. Wait and ask again |
| Port 8080 is taken | Run HAPI on 8082 and use that address in `.env`, or change it in Settings, and in the step 4 commands |
| Run history is empty | PostgreSQL is not running. The app works without it |

## Credits and licence

- **MedNav's engineering and artwork are our own:** the agent, router, computed facts, claim checker, web app, icons and tests.
- The idea of an agent that reads a record step by step was inspired by Google's public EHR Navigator demo. No code or artwork from it is used here.
- MedNav runs on tools made by others: MedGemma (Google), LangGraph, FastAPI, Next.js, HAPI FHIR and the IBM Plex fonts. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- The 20 larger patients were generated with [Synthea](https://github.com/synthetichealth/synthea). The eight small ones are hand-written. No real patient data is included.
- MedGemma weights are not included. Google's own terms apply to them.
- MedNav is released under the [Apache License 2.0](LICENSE). You may use, change and share it if you keep the licence and the [NOTICE](NOTICE).
