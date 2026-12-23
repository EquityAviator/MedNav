"""Final synthesis with structured claims + deterministic verification (P1-7)."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, date, datetime
from typing import Any

from app.agent.deps import AgentDeps, trace_entry
from app.agent.llm_calls import (
    NODE_TEMPERATURE,
    call_json_fast,
    call_tool_resilient,
    parse_prefilled_claims,
)
from app.agent.state import AgentState
from app.config.defaults import MAX_CONTEXT_TOKENS
from app.fhir.derived import derive_facts
from app.llm.errors import LLMConfigError, LLMError, LLMHTTPError
from app.tools.context_budget import estimate_tokens
from app.verifier.claims import (
    fact_id_for_index,
    format_verified_answer,
    inline_fact_ids,
    verify_claims,
)

FAST_CLAIMS_SHAPE = '{"claims":[{"text":"one sentence","fact_ids":["fact-1"]}]}'
# Starting MedGemma's reply for it switches off its hidden reasoning pass, which
# reasoning_effort alone does not do on long fact lists (measured 2026-12-19: 697
# of 700 tokens spent reasoning, empty answer; with this prefill 0 and 4.7 s).
CLAIMS_PREFILL = '{"claims":[{"text":"'
CLAIMS_STOP = ["\n\n\n", "<tool_call|>"]


def _parse_claims(content: Any) -> list[dict[str, Any]] | None:
    """Usable claims, or None. A reply where no claim cites anything is prose, not an answer."""
    claims = parse_prefilled_claims(content, CLAIMS_PREFILL)
    if claims is None:
        return None
    claims = normalize_claims(claims)
    if claims and not any(c["fact_ids"] for c in claims):
        return None
    return claims


def normalize_claims(claims: list[Any]) -> list[dict[str, Any]]:
    """Accept MedGemma's inline citation style ("... [fact-1, 2]") when fact_ids is missing."""
    out: list[dict[str, Any]] = []
    for claim in claims:
        if isinstance(claim, str):
            claim = {"text": claim}
        if not isinstance(claim, dict):
            continue
        ids = claim.get("fact_ids") if isinstance(claim.get("fact_ids"), list) else []
        if not ids:
            ids = inline_fact_ids(str(claim.get("text") or ""))
        out.append({**claim, "fact_ids": ids})
    return out

# Hybrid answering (design 09, H1): code reads the record and does the maths,
# MedGemma writes the answer to the exact question, the verifier checks it, and
# the code answer is the fallback. HYBRID_ANSWER=0 restores the earlier flow.
HYBRID_SYSTEM_PROMPT = (
    "You are MedNav, a clinical EHR navigator. Answer the user's question directly, "
    "in one to three short claims, using ONLY the record facts [fact-N] and the computed "
    "facts [calc-N] below. Computed facts were calculated by code from the record: use "
    "them for any age, count, change, earliest or latest, lowest or highest value. Never "
    "calculate, convert or estimate a number yourself. Copy numbers, units, codes and "
    "dates exactly. Answer exactly what was asked: if asked for a date, give the date; "
    "if asked for a code, give the code. Do not add interpretation such as high, low or "
    "controlled unless a fact states it. If several results share the latest date, report "
    "all of them, not one. Each claim must cite the ids it uses, exactly "
    "as shown in brackets. The facts describe this patient's health record only: if the "
    "question is about something else (the software, the system, other patients) or the "
    "facts do not contain the answer, return an empty claims list."
)


def hybrid_enabled() -> bool:
    return os.getenv("HYBRID_ANSWER", "1").strip().lower() not in {"0", "false", "no", "off"}


def today() -> date:
    """As-of date for derived ages; MEDNAV_TODAY pins it for reproducible evals."""
    pinned = os.getenv("MEDNAV_TODAY", "").strip()
    if pinned:
        try:
            return date.fromisoformat(pinned)
        except ValueError:
            pass
    return datetime.now(UTC).date()

CLAIMS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "A single clinical claim grounded in the cited facts.",
                    },
                    "fact_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Ids of the facts supporting this claim (e.g. fact-1).",
                    },
                },
                "required": ["text", "fact_ids"],
            },
        }
    },
    "required": ["claims"],
}

# (base_url, model) pairs that do not support json_schema mode; skip the wasted
# generation on every later query (it cost one full model call per run).
# Only a real capability signal marks a backend: the server rejecting the
# request (4xx) or answering without parseable JSON. A transient failure
# (5xx, timeout, connection) must not disable json_schema for the process.
_JSON_SCHEMA_UNSUPPORTED: set[tuple[str, str]] = set()
_REJECT_STATUSES = {400, 404, 405, 415, 422, 501}


def _claims_from_content(result: Any) -> Any:
    """Accept a bare {"claims": [...]} JSON reply on the tool-call path."""
    content = getattr(result, "content", None)
    if not isinstance(content, str) or "claims" not in content:
        return None
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):] if "{" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return None
    claims = data.get("claims") if isinstance(data, dict) else None
    return claims if isinstance(claims, list) else None


_LOOKUP_RE = re.compile(
    r"\b(?:latest|most\s+recent|last|newest|current|recent)\b", re.IGNORECASE
)


def _template_claims(state: AgentState, facts: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Answer a simple lookup straight from a code-read fact (roadmap Q1).

    Used only when every fact was read by the deterministic mapper and the answer
    is unambiguous: a single fact for a code-filtered or non-Observation plan, or
    the newest result of a code-filtered "latest ..." question (FHIR returns
    newest first). The answer then is the cited fact itself, so it is traceable
    by construction and identical on every run. Anything else goes to the model.
    """
    if not facts or any(f.get("extraction") != "code" for f in facts):
        return None
    plan = state.get("plan") or []
    # Only router plans: a model-chosen filter can be wrong (measured: a "stroke"
    # question filtered on the diabetes code), and the template would then show an
    # unrelated fact as the answer. Model plans go through synthesis instead.
    if len(plan) != 1 or state.get("plan_source") != "router":
        return None
    filtered = bool(plan[0].get("filter_code"))
    types = {f.get("source_type") for f in facts}
    if len(facts) == 1 and (filtered or types != {"Observation"}):
        return [{"text": str(facts[0]["fact"]), "fact_ids": [fact_id_for_index(0)]}]
    if filtered and len(types) == 1 and _LOOKUP_RE.search(str(state.get("question") or "")):
        # Several results can share the newest date (R-28): report all of them, not
        # whichever one the server listed first.
        newest = (facts[0].get("data") or {}).get("date")
        tied = [i for i, f in enumerate(facts) if newest and (f.get("data") or {}).get("date") == newest]
        return [{"text": str(facts[i]["fact"]), "fact_ids": [fact_id_for_index(i)]} for i in (tied or [0])]
    return None


def _computed_claims(
    state: AgentState, facts: list[dict[str, Any]], derived: list[dict[str, Any]]
) -> list[dict[str, Any]] | None:
    """Code's own summary of one named test (count, first, latest, change, range), or None.

    Shown when MedGemma's answer is unusable. Only for a router plan with a code filter:
    then the test was recognised in code, not guessed.
    """
    plan = state.get("plan") or []
    if len(plan) != 1 or state.get("plan_source") != "router" or not plan[0].get("filter_code"):
        return None
    if any(f.get("extraction") != "code" for f in facts):
        return None
    series = [d for d in derived if d["kind"] == "series"]
    return [{"text": d["text"], "fact_ids": [d["id"]]} for d in series] if 0 < len(series) <= 3 else None


def _backend_key(llm: Any) -> tuple[str, str]:
    config = getattr(llm, "config", None)
    return (str(getattr(config, "base_url", "")), str(getattr(config, "model", "")))


CLAIMS_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "submit_claims",
        "description": "Submit the final answer as claims, each linked to supporting fact ids.",
        "parameters": CLAIMS_SCHEMA,
    },
}


_ENDED_RE = re.compile(r"\bstatus (?:resolved|inactive|completed|stopped|cancelled|remission)\b")


def _shown_facts(
    facts: list[dict[str, Any]], derived: list[dict[str, Any]], max_tokens: int = MAX_CONTEXT_TOKENS
) -> set[int]:
    """Which facts fit the model's token ceiling: those behind computed facts, then ongoing, then newest.

    Fact numbers do not change, and code and the checker still use every fact.
    """
    key = {i for d in derived if d.get("kind") in ("series", "age") for i in d.get("fact_ids") or []}
    order = sorted(
        (i for i, f in enumerate(facts) if isinstance(f, dict)),  # already newest first
        key=lambda i: (fact_id_for_index(i) not in key, bool(_ENDED_RE.search(str(facts[i].get("fact") or "")))),
    )
    shown: set[int] = set()
    used = 0
    for index in order:
        used += estimate_tokens(_fact_lines(facts, {index}))
        if used > max_tokens and shown:
            break
        shown.add(index)
    return shown


def _fact_lines(facts: list[dict[str, Any]], shown: set[int] | None = None) -> str:
    lines: list[str] = []
    for index, fact in enumerate(facts):
        if not isinstance(fact, dict) or (shown is not None and index not in shown):
            continue
        lines.append(
            f"[{fact_id_for_index(index)}] ({fact.get('source_type', 'Resource')}/"
            f"{fact.get('source_id', '?')}): {fact.get('fact', '')}"
        )
    return "\n".join(lines)


_TREND_RE = re.compile(
    r"\b(?:chang\w*|trend\w*|over\s+time|improv\w*|wors\w*|progress\w*|history|went\s+(?:up|down)|"
    r"increas\w*|decreas\w*|compared?\s+(?:to|with)\s+(?:before|earlier|last))\b",
    re.IGNORECASE,
)


def _hybrid_messages(question: str, facts: list[dict[str, Any]], derived: list[dict[str, Any]]) -> list[dict[str, Any]]:
    shown = _shown_facts(facts, derived)
    content = f"Question: {question}\n\nRecord facts:\n{_fact_lines(facts, shown)}"
    if len(shown) < len(facts):
        content += f"\n({len(facts) - len(shown)} older or ended records are not listed here.)"
    if derived:
        computed = "\n".join(f"[{d['id']}] {d['text']}" for d in derived)
        content += f"\n\nComputed facts (by code, from the record facts):\n{computed}"
    if _TREND_RE.search(question):
        # Code reads the intent; the model is told what kind of answer is needed.
        content += (
            "\n\nThis question asks how values changed over time. Answer with the change "
            "stated in the computed facts. If a computed fact says no trend can be computed, "
            "say that plainly and give the result(s) that are on record."
        )
    return [{"role": "system", "content": HYBRID_SYSTEM_PROMPT}, {"role": "user", "content": content}]


def _feedback_message(rejected: list[dict[str, Any]]) -> dict[str, Any]:
    lines = [f"- \"{r.get('text', '')}\": {'; '.join(r.get('reasons') or [])}" for r in rejected[:5]]
    return {
        "role": "user",
        "content": (
            "The fact checker rejected these claims:\n" + "\n".join(lines) + "\n"
            "Rewrite the answer. Use only numbers, dates, units and words that appear in the "
            "facts you cite; for ages, counts and changes cite the calc-N facts."
        ),
    }


_NOT_FOUND_RE = re.compile(
    r"\b(?:do(?:es)? not|don't|doesn't)\s+(?:contain|mention|include|provide|have|show|list)\b"
    r"|\b(?:is|are|was|were) not (?:\w+ )?(?:mentioned|available|provided|recorded|listed|present|included|found)\b"
    r"|\bno (?:\w+ ){0,3}(?:information|mention|record|data)\b|\bunable to\b|\bcannot (?:determine|provide|answer)\b"
    r"|\bonly contains?\b",
    re.IGNORECASE,
)


async def _model_claims_hybrid(
    deps: AgentDeps, messages: list[dict[str, Any]], *, allow_slow_path: bool
) -> tuple[Any, Any, list[str], str]:
    """MedGemma's claims, by the backend's best structured-output route.

    Order: fast plain JSON (LM Studio), else json_schema where supported, else a
    tool call. With a code answer already in hand (``allow_slow_path`` False) only
    the primary route is tried once: the code answer is the fallback, so a slow
    rescue path would add latency without adding correctness.
    Returns (claims or None, last ChatResult or None, notes, method).
    """
    notes: list[str] = []
    result: Any = None
    if getattr(deps.llm, "supports_fast_json", False):
        claims, result, fast_notes = await call_json_fast(
            deps.llm, messages, "claims", FAST_CLAIMS_SHAPE,
            prefill=CLAIMS_PREFILL, stop=CLAIMS_STOP, parse=_parse_claims,
        )
        notes.extend(fast_notes)
        reply = str(getattr(result, "content", "") or "").strip()
        if not isinstance(claims, list) and reply:
            # A prose reply usually has the right content in the wrong form; asking
            # again for JSON costs ~1-2 s, the tool-call route 5-20 s of reasoning.
            again = [*messages, {"role": "assistant", "content": reply[:1500]},
                     {"role": "user", "content": "That reply was not JSON. Give the same answer as JSON only."}]
            claims, retry_result, retry_notes = await call_json_fast(
                deps.llm, again, "claims", FAST_CLAIMS_SHAPE,
                prefill=CLAIMS_PREFILL, stop=CLAIMS_STOP, parse=_parse_claims,
            )
            notes.extend(retry_notes)
            result = retry_result or result
            if claims is None and _NOT_FOUND_RE.search(reply):
                # Twice "the facts do not contain this", in prose: that is the empty list
                # the prompt asks for. The tool-call rescue took 20-45 s to say the same.
                claims = []
        if isinstance(claims, list) or not allow_slow_path:
            return (claims if isinstance(claims, list) else None), result, notes, "hybrid_fast_json"
    else:
        key = _backend_key(deps.llm)
        if key not in _JSON_SCHEMA_UNSUPPORTED:
            try:
                result = await deps.llm.chat_json(
                    messages, CLAIMS_SCHEMA, name="claims", temperature=NODE_TEMPERATURE, max_tokens=2048
                )
                notes.extend(result.parse_errors)
                claims = result.structured_data.get("claims") if isinstance(result.structured_data, dict) else None
                if isinstance(claims, list):
                    return claims, result, notes, "hybrid_json_schema"
                if key[0]:
                    _JSON_SCHEMA_UNSUPPORTED.add(key)
            except LLMHTTPError as exc:
                notes.append(f"hybrid json_schema attempt failed: {type(exc).__name__}: {exc}")
                if exc.status_code in _REJECT_STATUSES and key[0]:
                    _JSON_SCHEMA_UNSUPPORTED.add(key)
            if not allow_slow_path and key not in _JSON_SCHEMA_UNSUPPORTED:
                return None, result, notes, "hybrid_json_schema"
    outcome = await call_tool_resilient(
        deps.llm, messages, [CLAIMS_TOOL], "submit_claims", attempts=2 if allow_slow_path else 1
    )
    notes.extend(outcome.parse_errors)
    claims = outcome.tool_call.arguments.get("claims") if outcome.ok else (
        _claims_from_content(outcome.result) if outcome.result is not None else None
    )
    return (claims if isinstance(claims, list) else None), outcome.result or result, notes, "hybrid_tool_call"


async def final_synthesis(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """Combine retrieved facts into structured claims, then verify deterministically."""
    facts = state.get("retrieved_facts") or []
    await deps.emitter.emit(
        type="step_start",
        step="final_synthesis",
        direction="model_to_answer",
        summary=f"Synthesizing a grounded answer from {len(facts)} fact(s)",
        data={"fact_count": len(facts)},
    )
    if hybrid_enabled():
        return await _final_synthesis_hybrid(state, deps, facts)

    messages = [
        {
            "role": "system",
            "content": (
                "You are a clinical EHR navigator. Write the final answer as a list of claims "
                "grounded ONLY in the provided facts. Every number, date, and unit must come "
                "from the cited facts. Each claim must cite one or more fact_ids exactly as "
                "shown in brackets (e.g. fact-1). If the facts do not answer the question, "
                "return an empty claims list. Do not invent information."
            ),
        },
        {
            "role": "user",
            "content": f"Question: {state['question']}\n\nFacts:\n{_fact_lines(facts)}",
        },
    ]

    parse_errors: list[str] = []
    backend = state.get("backend", "")
    backend_model = state.get("backend_model", "")
    last_result: Any = None

    # 0) Simple lookups answered from code-read facts need no model call.
    claims_raw = _template_claims(state, facts)
    method = "template" if claims_raw is not None else "model"

    # 0b) Fast path: plain JSON with hidden reasoning off (LM Studio). On MedGemma
    # json_schema and tool calls force ~150-650 reasoning tokens; this does not.
    if claims_raw is None and getattr(deps.llm, "supports_fast_json", False):
        fast_claims, fast_result, notes = await call_json_fast(
            deps.llm, messages, "claims", '{"claims":[{"text":"one sentence","fact_ids":["fact-1"]}]}'
        )
        parse_errors.extend(notes)
        if fast_result is not None:
            last_result = fast_result
            deps.emitter.set_backend(fast_result.backend, fast_result.backend_model)
            backend, backend_model = fast_result.backend, fast_result.backend_model
        # An explicit empty list is a valid answer ("the facts do not answer this").
        if isinstance(fast_claims, list):
            claims_raw, method = fast_claims, "fast_json"

    # 1) Prefer response_format json_schema where the backend supports it, but not
    # where the fast path exists: there it costs a full reasoning pass.
    key = _backend_key(deps.llm)
    if (claims_raw is None and key not in _JSON_SCHEMA_UNSUPPORTED
            and not getattr(deps.llm, "supports_fast_json", False)):
        try:
            result = await deps.llm.chat_json(
                messages,
                CLAIMS_SCHEMA,
                name="claims",
                temperature=NODE_TEMPERATURE,
                max_tokens=2048,
            )
            last_result = result
            deps.emitter.set_backend(result.backend, result.backend_model)
            backend, backend_model = result.backend, result.backend_model
            parse_errors.extend(result.parse_errors)
            if isinstance(result.structured_data, dict):
                claims_raw = result.structured_data.get("claims")
            if not isinstance(claims_raw, list) and key[0]:
                _JSON_SCHEMA_UNSUPPORTED.add(key)
        except LLMHTTPError as exc:
            parse_errors.append(f"synthesis json_schema attempt failed: {type(exc).__name__}: {exc}")
            if exc.status_code in _REJECT_STATUSES and key[0]:
                _JSON_SCHEMA_UNSUPPORTED.add(key)
        except LLMError as exc:
            parse_errors.append(f"synthesis json_schema attempt failed: {type(exc).__name__}: {exc}")

    # 2) Fallback: structured tool call (reliable on MedGemma 2 E4B), with retry.
    if not isinstance(claims_raw, list):
        outcome = await call_tool_resilient(deps.llm, messages, [CLAIMS_TOOL], "submit_claims")
        parse_errors.extend(outcome.parse_errors)
        if outcome.result is not None:
            last_result = outcome.result
            deps.emitter.set_backend(outcome.result.backend, outcome.result.backend_model)
            backend, backend_model = outcome.result.backend, outcome.result.backend_model
        if outcome.ok:
            claims_raw = outcome.tool_call.arguments.get("claims")
        elif outcome.result is not None:
            claims_raw = _claims_from_content(outcome.result)
            if isinstance(claims_raw, list):
                parse_errors.append("synthesis: accepted JSON claims from message content")

    if not isinstance(claims_raw, list):
        reason = "synthesis did not return a structured claims list"
        parse_errors.append(reason)
        await deps.emitter.emit(
            type="error",
            step="final_synthesis",
            direction="model_to_answer",
            summary="Synthesis unavailable — no structured claims returned",
            data={"reason": reason, "fact_count": len(facts)},
        )
        return {
            "synthesis_error": reason,
            "parse_errors": parse_errors,
            "current_step": "final_synthesis",
            "backend": backend,
            "backend_model": backend_model,
            "trace": [trace_entry("final_synthesis", ok=False, reason=reason)],
        }

    if claims_raw == []:
        # The prompt asks for an empty list when the facts do not answer the question;
        # that is an honest "nothing relevant was found", not a model failure.
        await deps.emitter.emit(
            type="step_complete",
            step="final_synthesis",
            direction="model_to_answer",
            summary="The retrieved records do not answer this question",
            data={"answer_state": "no_data", "fact_count": len(facts)},
        )
        return {
            "facts_do_not_answer": True,
            "claims": [],
            "parse_errors": parse_errors,
            "current_step": "final_synthesis",
            "backend": backend,
            "backend_model": backend_model,
            "trace": [trace_entry("final_synthesis", ok=True, method=method, outcome="facts_do_not_answer")],
        }

    verification = verify_claims(claims_raw, facts)
    claim_stats = {
        "pre_verifier": verification.pre_verifier_count,
        "post_verifier": verification.post_verifier_count,
        "rejected": len(verification.rejected),
    }

    if not verification.verified:
        reason = "all synthesized claims failed deterministic verification"
        await deps.emitter.emit(
            type="error",
            step="final_synthesis",
            direction="model_to_answer",
            summary="Synthesis unavailable — no verified claims remained",
            data={"reason": reason, "claim_stats": claim_stats},
        )
        return {
            "synthesis_error": reason,
            "claims": [],
            "rejected_claims": verification.rejected,
            "claim_stats": claim_stats,
            "parse_errors": parse_errors,
            "current_step": "final_synthesis",
            "backend": backend,
            "backend_model": backend_model,
            "trace": [
                trace_entry(
                    "final_synthesis",
                    ok=False,
                    reason=reason,
                    claim_stats=claim_stats,
                )
            ],
        }

    final_answer = format_verified_answer(
        verification.verified,
        truncation_notes=state.get("truncation_notes") or [],
    )
    await deps.emitter.emit(
        type="step_complete",
        step="final_synthesis",
        direction="model_to_answer",
        summary=(
            f"Grounded answer ready: {claim_stats['post_verifier']} verified claim(s), "
            f"{claim_stats['rejected']} rejected"
        ),
        data={
            "answer_state": "grounded",
            "claim_stats": claim_stats,
            "usage": last_result.usage if last_result is not None else {},
        },
    )
    await deps.emitter.emit(
        type="final",
        step="final_synthesis",
        direction="model_to_answer",
        summary="Final grounded answer ready",
        data={"answer_state": "grounded", "claim_stats": claim_stats},
    )
    return {
        "final_answer": final_answer,
        "answer_state": "grounded",
        "claims": verification.verified,
        "rejected_claims": verification.rejected,
        "claim_stats": claim_stats,
        "synthesis_error": None,
        "parse_errors": parse_errors,
        "current_step": "final_synthesis",
        "backend": backend,
        "backend_model": backend_model,
        "trace": [trace_entry("final_synthesis", ok=True, claim_stats=claim_stats, method=method)],
    }


async def _final_synthesis_hybrid(
    state: AgentState, deps: AgentDeps, facts: list[dict[str, Any]]
) -> dict[str, Any]:
    """Code reads and computes, MedGemma answers, the verifier checks, code backs up."""
    derived = derive_facts(facts, today=today())
    truncation_notes = state.get("truncation_notes") or []
    backend = state.get("backend", "")
    backend_model = state.get("backend_model", "")
    parse_errors: list[str] = []

    # 1) Code answer first: shown at once, and the fallback if the model fails.
    template = _template_claims(state, facts)
    code_verification = verify_claims(template, facts) if template is not None else None
    draft_answer: str | None = None
    if code_verification is not None and code_verification.verified:
        draft_answer = format_verified_answer(code_verification.verified, truncation_notes=truncation_notes)
        await deps.emitter.emit(
            type="flow",
            step="final_synthesis",
            direction="model_to_answer",
            summary="Quick answer read from the record by code; MedGemma is writing the full answer",
            data={"draft_answer": draft_answer, "draft_source": "code"},
        )

    # 2) MedGemma writes the answer from record facts + computed facts, with one
    #    corrective retry if the verifier rejects every claim.
    messages = _hybrid_messages(str(state["question"]), facts, derived)
    claims_raw: Any = None
    last_result: Any = None
    method = "hybrid"
    model_verification = None
    retried = False
    try:
        claims_raw, last_result, notes, method = await _model_claims_hybrid(
            deps, messages, allow_slow_path=draft_answer is None
        )
        parse_errors.extend(notes)
        if isinstance(claims_raw, list):
            claims_raw = normalize_claims(claims_raw)
        if isinstance(claims_raw, list) and claims_raw:
            model_verification = verify_claims(claims_raw, facts, derived)
            if not model_verification.verified:
                retried = True
                retry_messages = [
                    *messages,
                    {"role": "assistant", "content": json.dumps({"claims": claims_raw})},
                    _feedback_message(model_verification.rejected),
                ]
                retry_claims, retry_result, retry_notes, _ = await _model_claims_hybrid(
                    deps, retry_messages, allow_slow_path=False
                )
                parse_errors.extend(retry_notes)
                last_result = retry_result or last_result
                if isinstance(retry_claims, list):
                    retry_claims = normalize_claims(retry_claims)
                if isinstance(retry_claims, list) and retry_claims:
                    second = verify_claims(retry_claims, facts, derived)
                    if second.verified:
                        second.rejected = [*model_verification.rejected, *second.rejected]
                        second.pre_verifier_count += model_verification.pre_verifier_count
                        model_verification, claims_raw = second, retry_claims
    except LLMConfigError:
        raise
    except LLMError as exc:
        parse_errors.append(f"hybrid synthesis: model unavailable: {type(exc).__name__}: {exc}")
        claims_raw = None
    if last_result is not None:
        deps.emitter.set_backend(last_result.backend, last_result.backend_model)
        backend, backend_model = last_result.backend, last_result.backend_model

    common = {
        "derived_facts": derived,
        "draft_answer": draft_answer,
        "parse_errors": parse_errors,
        "current_step": "final_synthesis",
        "backend": backend,
        "backend_model": backend_model,
    }
    trace_info = {"method": method, "retried": retried, "derived_count": len(derived)}

    if code_verification is None and claims_raw != []:
        computed = _computed_claims(state, facts, derived)
        code_verification = verify_claims(computed, facts, derived) if computed else None

    # 3) Pick the answer: verified model claims, else the code answer, else an honest terminal.
    if model_verification is not None and model_verification.verified:
        verification, answer_source = model_verification, "model"
    elif code_verification is not None and code_verification.verified:
        verification, answer_source = code_verification, "code_fallback"
        if model_verification is not None:
            verification.rejected = model_verification.rejected
        trace_info["method"] = "template"
    elif claims_raw == []:
        await deps.emitter.emit(
            type="step_complete",
            step="final_synthesis",
            direction="model_to_answer",
            summary="The retrieved records do not answer this question",
            data={"answer_state": "no_data", "fact_count": len(facts)},
        )
        return {**common, "facts_do_not_answer": True, "claims": [],
                "trace": [trace_entry("final_synthesis", ok=True, outcome="facts_do_not_answer", **trace_info)]}
    else:
        if model_verification is not None:
            reason = "all synthesized claims failed deterministic verification"
            rejected = model_verification.rejected
            claim_stats = {"pre_verifier": model_verification.pre_verifier_count, "post_verifier": 0,
                           "rejected": len(rejected)}
        else:
            reason = "synthesis did not return a structured claims list"
            rejected, claim_stats = [], {}
            parse_errors.append(reason)
        await deps.emitter.emit(
            type="error",
            step="final_synthesis",
            direction="model_to_answer",
            summary="Synthesis unavailable — no verified answer",
            data={"reason": reason, "fact_count": len(facts), "claim_stats": claim_stats},
        )
        return {**common, "synthesis_error": reason, "claims": [], "rejected_claims": rejected,
                "claim_stats": claim_stats,
                "trace": [trace_entry("final_synthesis", ok=False, reason=reason, **trace_info)]}

    claim_stats = {
        "pre_verifier": verification.pre_verifier_count,
        "post_verifier": verification.post_verifier_count,
        "rejected": len(verification.rejected),
    }
    final_answer = format_verified_answer(verification.verified, truncation_notes=truncation_notes)
    summary_by_source = {
        "model": "MedGemma answer verified against the record",
        "code_fallback": "Answer read from the record by code (MedGemma's answer was not usable)",
    }
    await deps.emitter.emit(
        type="step_complete",
        step="final_synthesis",
        direction="model_to_answer",
        summary=f"{summary_by_source[answer_source]}: {claim_stats['post_verifier']} verified claim(s), "
                f"{claim_stats['rejected']} rejected",
        data={"answer_state": "grounded", "answer_source": answer_source, "claim_stats": claim_stats,
              "usage": last_result.usage if last_result is not None else {}},
    )
    await deps.emitter.emit(
        type="final",
        step="final_synthesis",
        direction="model_to_answer",
        summary="Final grounded answer ready",
        data={"answer_state": "grounded", "answer_source": answer_source, "claim_stats": claim_stats},
    )
    return {
        **common,
        "final_answer": final_answer,
        "answer_state": "grounded",
        "answer_source": answer_source,
        "claims": verification.verified,
        "rejected_claims": verification.rejected,
        "claim_stats": claim_stats,
        "synthesis_error": None,
        "trace": [trace_entry("final_synthesis", ok=True, claim_stats=claim_stats,
                              answer_source=answer_source, **trace_info)],
    }


def route_after_synthesis(state: AgentState) -> str:
    if state.get("synthesis_error"):
        return "synthesis_failed"
    if state.get("facts_do_not_answer"):
        return "no_data"
    return "done"
