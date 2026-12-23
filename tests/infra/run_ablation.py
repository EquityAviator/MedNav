"""Run tests/ablation_set.json through the agent in three modes, in this process.

  code    router + record reader + computed facts; the model is never called.
  model   MedGemma plans and writes from the record facts. No router, no code answer,
          no computed facts, no claim checker: its claims are shown exactly as written.
  hybrid  the app as shipped.

All modes share the same FHIR reading and fact sentences. The switches live here and not
in the app, so the app has no setting that shows unchecked answers. Finished questions
are kept, so an interrupted run resumes.

Usage: python tests/infra/run_ablation.py <out dir> --modes code model hybrid [--split pilot]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
SET = json.loads((ROOT / "tests" / "ablation_set.json").read_text(encoding="utf-8"))
os.environ["LLM_CACHE_ENABLED"] = "0"
os.environ["HYBRID_ANSWER"] = "1"
os.environ["MEDNAV_TODAY"] = SET["as_of"]

from app.agent.deps import AgentDeps  # noqa: E402
from app.agent.graph import run_agent  # noqa: E402
from app.agent.nodes import planning, synthesis  # noqa: E402
from app.events.schema import EventEmitter  # noqa: E402
from app.fhir.client import FHIRClient, FHIRConfig  # noqa: E402
from app.fhir.derived import derive_facts  # noqa: E402
from app.llm.client import ConfigurableLLMClient, LLMConfig  # noqa: E402
from app.llm.errors import LLMConnectionError  # noqa: E402
from app.verifier.claims import ClaimVerification, format_verified_answer, verify_claims  # noqa: E402

MODEL_URL, MODEL = "http://127.0.0.1:1234/v1", "medgemma-2-e4b-it"
MAX_LISTED = 20
_ORIGINAL = {"route": planning.route_question, "final": synthesis.final_synthesis,
             "template": synthesis._template_claims, "derive": synthesis.derive_facts, "verify": synthesis.verify_claims}


class NoModel:
    """Stands in for the model in code mode: any call fails, as if LM Studio were off."""

    backend = "none"
    config = None
    supports_fast_json = True

    async def chat(self, *args: Any, **kwargs: Any) -> Any:
        raise LLMConnectionError("code-only mode")

    chat_json = chat_with_tool_call = chat


async def code_synthesis(state: Any, deps: Any) -> dict[str, Any]:
    """The best answer code can give alone: the exact record, else computed facts, else the list."""
    facts = state.get("retrieved_facts") or []
    claims = _ORIGINAL["template"](state, facts)
    method = "template"
    if claims and facts[0].get("source_type") == "Patient":
        claims = None  # the computed age answers more than the bare birth date does
    if claims is None:
        derived = [d for d in derive_facts(facts, today=synthesis.today()) if d["kind"] in ("series", "age")]
        if derived and len(derived) <= 3:
            method, claims = "computed", [{"text": d["text"], "fact_ids": d["fact_ids"]} for d in derived]
        else:
            method = "list"
            claims = [{"text": f["fact"], "fact_ids": [f"fact-{i + 1}"]} for i, f in enumerate(facts[:MAX_LISTED])]
    return {"claims": claims, "answer_state": "grounded", "answer_source": f"code_{method}", "synthesis_error": None,
            "final_answer": format_verified_answer(claims, truncation_notes=state.get("truncation_notes") or [])}


def accept_all(claims: Any, facts: Any, derived: Any = None) -> ClaimVerification:
    kept = [c for c in claims if isinstance(c, dict) and str(c.get("text") or "").strip()]
    return ClaimVerification(verified=kept, rejected=[], pre_verifier_count=len(kept))


def set_mode(mode: str) -> None:
    planning.route_question = _ORIGINAL["route"]
    synthesis.final_synthesis = _ORIGINAL["final"]
    synthesis._template_claims = _ORIGINAL["template"]
    synthesis.derive_facts = _ORIGINAL["derive"]
    synthesis.verify_claims = _ORIGINAL["verify"]
    if mode == "code":
        synthesis.final_synthesis = code_synthesis
    elif mode == "model":
        planning.route_question = lambda question, manifest: None
        synthesis._template_claims = lambda state, facts: None
        synthesis.derive_facts = lambda facts, today: []
        synthesis.verify_claims = accept_all


async def ask(mode: str, q: dict[str, Any], fhir: Any, llm: Any) -> dict[str, Any]:
    started = time.perf_counter()
    draft_ms: list[int] = []

    async def sink(event: dict[str, Any]) -> None:
        if (event.get("data") or {}).get("draft_answer") and not draft_ms:
            draft_ms.append(int((time.perf_counter() - started) * 1000))

    deps = AgentDeps(llm=NoModel() if mode == "code" else llm, fhir=fhir, emitter=EventEmitter(sink=sink))
    state = await run_agent(deps, q["patient_id"], q["question"])
    ms = int((time.perf_counter() - started) * 1000)
    row = {"id": q["id"], "mode": mode, "ms": ms, "draft_ms": draft_ms[0] if draft_ms else None,
           **{k: state.get(k) for k in ("answer_state", "answer_source", "final_answer", "draft_answer", "claims",
                                        "plan", "plan_source", "rejected_claims", "truncation_notes", "parse_errors",
                                        "scope_category")}}
    if mode == "model" and state.get("claims"):
        facts = state.get("retrieved_facts") or []
        row["checker_would_reject"] = verify_claims(state["claims"], facts).rejected
    return row


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--modes", nargs="+", default=["code", "model", "hybrid"])
    parser.add_argument("--split", choices=["pilot", "test"])
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    chosen = [q for q in SET["questions"] if args.split in (None, q["split"])]
    llm = ConfigurableLLMClient(LLMConfig(base_url=MODEL_URL, model=MODEL))
    async with llm, FHIRClient(FHIRConfig(base_url="http://127.0.0.1:8082/fhir", timeout_seconds=60)) as fhir:
        for mode in args.modes:
            path = args.out / f"{mode}.jsonl"
            done = {json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()
            todo = [q for q in chosen if q["id"] not in done]
            set_mode(mode)
            if mode != "code" and todo:
                await ask(mode, todo[0], fhir, llm)  # warm the model; result discarded
            with path.open("a", encoding="utf-8") as handle:
                for i, q in enumerate(todo, 1):
                    row = await ask(mode, q, fhir, llm)
                    handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                    handle.flush()
                    if i % 20 == 0:
                        print(mode, i, "/", len(todo), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
