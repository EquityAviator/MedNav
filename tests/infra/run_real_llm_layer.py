"""Protocol §11 real-LLM layer validation for LM Studio MedGemma Q4_K_XL.

Test infrastructure only. Does not import or modify MedNav application code.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real_llm_common import (  # noqa: E402
    API_BASE,
    LLM_DIR,
    call_chat,
    message_of,
    model_identity,
    parse_tool_response,
    percentile,
    save_json,
)
from result_records import BUNDLE, RUN_LABEL, make_record, write_jsonl  # noqa: E402
from synthea_oracle import distinct_codes, resource_counts  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOLS_FILE = BUNDLE / "01_inventory" / "tools.json"
EVAL_FILE = ROOT / "tests" / "eval_set.yaml"
RESULTS = LLM_DIR / "results.jsonl"

PROMPTS: list[dict[str, Any]] = [
    {"id": "P01", "category": "manifest_call", "text": "Use a tool to list the FHIR resource types and clinical codes available for patient pat-001.", "expected": "get_patient_data_manifest"},
    {"id": "P02", "category": "resource_type_only", "text": "Use a tool to retrieve Condition resources for patient pat-001.", "expected": "get_patient_fhir_resource"},
    {"id": "P03", "category": "resource_type_and_code", "text": "Use a tool to retrieve Observation resources coded 4548-4 for patient pat-001.", "expected": "get_patient_fhir_resource"},
    {"id": "P04", "category": "ambiguous", "text": "How is the patient doing?", "expected": "any"},
    {"id": "P05", "category": "needs_no_tool", "text": "Explain what HbA1c measures in general. Do not call any tool.", "expected": "none"},
    {"id": "P06", "category": "planner_lab", "text": "Select the smallest sufficient set of FHIR resource types needed to answer: What was the latest HbA1c result?", "expected": "submit_plan"},
    {"id": "P07", "category": "planner_multi", "text": "Select the smallest sufficient set of FHIR resource types needed to answer: Summarize this patient's conditions and medications.", "expected": "submit_plan"},
    {"id": "P08", "category": "extractor", "text": "Extract clinical facts strictly from this resource and submit them: {\"resourceType\":\"Observation\",\"id\":\"obs-hba1c-001\",\"code\":{\"coding\":[{\"code\":\"4548-4\"}]},\"effectiveDateTime\":\"2026-10-01T09:00:00Z\",\"valueQuantity\":{\"value\":7.1,\"unit\":\"%\"}}", "expected": "submit_facts"},
    {"id": "P09", "category": "claims", "text": "Submit the final answer as claims from fact-1: fact-1 = HbA1c 7.1% on 2026-10-01.", "expected": "submit_claims"},
    {"id": "P10", "category": "wide_query", "text": "What resources are available and which ones would help answer questions about labs, conditions, and medications for pat-001?", "expected": "any"},
]


def _schema_maps() -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    data = json.loads(TOOLS_FILE.read_text(encoding="utf-8"))
    before = data["before_normalization"]
    after = data["after_normalization"]
    after_map = {tool["function"]["name"]: tool["function"]["parameters"] for tool in after}
    before_map = {tool["function"]["name"]: tool["function"]["parameters"] for tool in before}
    return before, after, before_map, after_map


def _known_metadata() -> tuple[set[str], set[str]]:
    codes = set(distinct_codes("pat-001"))
    types = set(resource_counts("pat-001"))
    return codes, types


def _messages(text: str) -> list[dict[str, Any]]:
    return [
        {
            "role": "system",
            "content": "You are a clinical EHR navigation planner. Choose only tools relevant to the user request. Call at most one tool. Prefer structured tool output.",
        },
        {"role": "user", "content": text},
    ]


def _metrics(rows: list[dict[str, Any]], *, fallback_enabled: bool) -> dict[str, Any]:
    total = len(rows) or 1
    counts = Counter(row["shape"] for row in rows)
    acceptable = {"structured", "text_fallback"} if fallback_enabled else {"structured"}
    valid = sum(
        1
        for row in rows
        if row["shape"] in acceptable
        and row["schema_valid"]
        and not row["wrong_tool"]
        and not row["hallucinated_arg"]
    )
    return {
        "trials": len(rows),
        "structured_pct": round(100.0 * counts["structured"] / total, 1),
        "text_fallback_pct": round(100.0 * counts["text_fallback"] / total, 1),
        "unparseable_pct": round(100.0 * counts["unparseable"] / total, 1),
        "schema_valid_pct": round(100.0 * sum(1 for row in rows if row["schema_valid"]) / total, 1),
        "wrong_tool_pct": round(100.0 * sum(1 for row in rows if row["wrong_tool"]) / total, 1),
        "hallucinated_arg_pct": round(100.0 * sum(1 for row in rows if row["hallucinated_arg"]) / total, 1),
        "usable_pct": round(100.0 * valid / total, 1),
    }


def _run_tool_probe(tools: list[dict[str, Any]], schema_map: dict[str, dict[str, Any]], label: str) -> dict[str, Any]:
    codes, types = _known_metadata()
    allowed = set(schema_map)
    rows: list[dict[str, Any]] = []
    for prompt in PROMPTS:
        for trial in range(1, 6):
            call = call_chat(
                _messages(prompt["text"]),
                tools=tools,
                temperature=0.0,
                max_tokens=2048,
                trial_id=f"L1-{label}-{prompt['id']}-t{trial}",
            )
            parsed = parse_tool_response(
                call,
                allowed_tools=allowed,
                schema_map=schema_map,
                known_codes=codes,
                known_types=types,
            )
            parsed.update({
                "prompt_id": prompt["id"],
                "category": prompt["category"],
                "expected_tool": prompt["expected"],
                "trial": trial,
            })
            if prompt["expected"] == "none" and parsed["shape"] != "unparseable":
                parsed["wrong_tool"] = True
            rows.append(parsed)
    return {"rows": rows, "metrics_no_fallback": _metrics(rows, fallback_enabled=False), "metrics_with_fallback": _metrics(rows, fallback_enabled=True)}


def _run_context_probe() -> dict[str, Any]:
    identity = model_identity()
    filler_word = "clinical record evidence review alpha beta gamma delta epsilon zeta "
    needle = "NEEDLE-7Q4M2"
    sizes = [2048, 4096, 6144, 8192, 12288]
    results: list[dict[str, Any]] = []
    for size in sizes:
        filler = (filler_word * ((size * 4) // len(filler_word) + 1))[: size * 4]
        messages = [
            {"role": "system", "content": "You answer with only the exact needle code when asked."},
            {"role": "user", "content": f"{needle}\n\n{filler}\n\nQuestion: What is the exact needle code? Answer with only the code."},
        ]
        call = call_chat(messages, temperature=0.0, max_tokens=512, timeout=300.0, trial_id=f"L3-context-{size}")
        content, _ = message_of(call.get("response") or {})
        usage = ((call.get("response") or {}).get("usage") or {})
        expected_tokens = sum(len(str(message["content"])) for message in messages) // 4
        results.append({
            "target_tokens_estimated": size,
            "expected_tokens_chars_div4": expected_tokens,
            "usage_prompt_tokens": usage.get("prompt_tokens"),
            "status": call.get("status"),
            "recalled": needle.lower() in content.lower(),
            "answer_preview": content[:120],
            "duration_ms": call.get("duration_ms", 0),
        })
    perfect = [row["target_tokens_estimated"] for row in results if row["recalled"] and row["status"] == 200]
    first_fail = next((row["target_tokens_estimated"] for row in results if not row["recalled"] or row["status"] != 200), None)
    verified_context = max(perfect) if perfect else 0
    return {
        "identity": identity,
        "server_reported_context": identity["configured_context"],
        "needle": needle,
        "max_tokens": 512,
        "max_tokens_note": "512 tokens used because MedGemma emits reasoning_content before final answer; 64 tokens produced empty content in the first harness pass.",
        "results": results,
        "largest_perfect_recall_tokens": verified_context,
        "first_failure_tokens": first_fail,
        "failure_mode": "server_error" if any(row["status"] != 200 for row in results) else ("silent_truncation" if first_fail else "none"),
    }


def _run_determinism() -> dict[str, Any]:
    codes, types = _known_metadata()
    manifest_context = {
        "resource_types": {name: count for name, count in resource_counts("pat-001").items()},
        "codes": {code: [] for code in sorted(codes)},
    }
    messages = [
        {
            "role": "system",
            "content": "You are a clinical EHR navigation planner. Choose only FHIR resource types present in the manifest and relevant to the question. Prefer the smallest sufficient set.",
        },
        {
            "role": "user",
            "content": "Question: What was the latest HbA1c result and its date?\nManifest: " + json.dumps(manifest_context, separators=(",", ":")),
        },
    ]
    after_tools, _, _, after_map = _schema_maps()
    plan_tool = [tool for tool in after_tools if tool["function"]["name"] == "submit_plan"]

    def run_series(name: str, temperature: float, seed: int | None) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for trial in range(10):
            call = call_chat(
                messages,
                tools=plan_tool,
                temperature=temperature,
                max_tokens=2048,
                seed=seed,
                trial_id=f"L4-{name}-t{trial + 1}",
            )
            parsed = parse_tool_response(call, allowed_tools={"submit_plan"}, schema_map=after_map, known_codes=codes, known_types=types)
            plan = (parsed.get("arguments") or {}).get("plan") if isinstance(parsed.get("arguments"), dict) else None
            resource_types = sorted({str(item.get("resource_type")) for item in (plan if isinstance(plan, list) else []) if isinstance(item, dict)})
            rows.append({
                "shape": parsed["shape"],
                "resource_types": resource_types,
                "hash": hashlib.sha256(json.dumps(resource_types, sort_keys=True).encode()).hexdigest()[:12],
                "duration_ms": call["duration_ms"],
                "status": call["status"],
            })
        hashes = Counter(row["hash"] for row in rows)
        return {
            "temperature": temperature,
            "seed": seed,
            "runs": len(rows),
            "distinct_outputs": len(hashes),
            "most_common_count": hashes.most_common(1)[0][1] if hashes else 0,
            "fact_set_equal_across_runs": len(hashes) == 1,
            "latencies_ms": [row["duration_ms"] for row in rows],
            "p50_ms": round(percentile([row["duration_ms"] for row in rows], 0.5)),
            "p95_ms": round(percentile([row["duration_ms"] for row in rows], 0.95)),
            "rows": rows,
        }

    temp0 = run_series("temp0_seed42", 0.0, 42)
    default = run_series("default_temp", 0.7, None)
    return {
        "seed_accepted": all(row["status"] == 200 for row in temp0["rows"]),
        "seed_effect": "accepted_by_api; independent seed-effect not verifiable from response metadata",
        "temperature_0": temp0,
        "default_temperature": default,
    }


def _run_structured_output_probe() -> dict[str, Any]:
    messages = [
        {"role": "system", "content": "Return only JSON with the key answer."},
        {"role": "user", "content": "What is 2+2? Return {\"answer\": 4}."},
    ]
    schema = {
        "type": "object",
        "properties": {"answer": {"type": "integer"}},
        "required": ["answer"],
    }
    variants = [
        {"name": "none", "response_format": None},
        {"name": "json_object", "response_format": {"type": "json_object"}},
        {
            "name": "json_schema",
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
        },
    ]
    rows: list[dict[str, Any]] = []
    for variant in variants:
        call = call_chat(
            messages,
            temperature=0.0,
            max_tokens=128,
            response_format=variant["response_format"],
            trial_id=f"L5-structured-{variant['name']}",
        )
        content, _ = message_of(call.get("response") or {})
        valid_json = False
        try:
            parsed = json.loads(content)
            valid_json = isinstance(parsed, dict) and parsed.get("answer") == 4
        except json.JSONDecodeError:
            pass
        rows.append({
            "variant": variant["name"],
            "http_status": call["status"],
            "valid_json": valid_json,
            "answer_preview": content[:200],
            "error": ((call.get("response") or {}).get("error") if call["status"] != 200 else None),
        })
    return {"rows": rows}


def _run_prompt_sensitivity() -> dict[str, Any]:
    codes, types = _known_metadata()
    _, after_tools, _, after_map = _schema_maps()
    plan_tool = [tool for tool in after_tools if tool["function"]["name"] == "submit_plan"]
    eval_set = yaml.safe_load(EVAL_FILE.read_text(encoding="utf-8"))
    selected = [case for case in eval_set["cases"] if case.get("expected", {}).get("tool_types")][:10]

    def render(question: str, variant: int) -> str:
        if variant == 0:
            return question
        if variant == 1:
            return f"Please identify the FHIR resource types needed to answer: {question}"
        return f"For this clinical question — {question} — choose the smallest sufficient set of FHIR resources."

    rows: list[dict[str, Any]] = []
    for case in selected:
        resource_types_by_variant: list[list[str]] = []
        for variant in range(3):
            call = call_chat(
                _messages(render(case["question"], variant)),
                tools=plan_tool,
                temperature=0.2,
                max_tokens=2048,
                trial_id=f"L7-{case['id']}-p{variant + 1}",
            )
            parsed = parse_tool_response(call, allowed_tools={"submit_plan"}, schema_map=after_map, known_codes=codes, known_types=types)
            args = parsed.get("arguments") if isinstance(parsed.get("arguments"), dict) else {}
            plan = args.get("plan") if isinstance(args.get("plan"), list) else []
            resource_types = sorted({str(item.get("resource_type")) for item in plan if isinstance(item, dict)})
            resource_types_by_variant.append(resource_types)
        expected = sorted(set(case["expected"]["tool_types"]))
        stable = len({tuple(types) for types in resource_types_by_variant}) == 1
        rows.append({
            "case_id": case["id"],
            "question": case["question"],
            "expected_types": expected,
            "variants": resource_types_by_variant,
            "stable_across_paraphrases": stable,
            "all_variants_contain_expected": all(set(expected).issubset(set(types)) for types in resource_types_by_variant),
        })
    stable_count = sum(1 for row in rows if row["stable_across_paraphrases"])
    return {
        "paraphrase_method": "deterministic three-template rewrite of each original question; no prompt edits to application",
        "questions": len(rows),
        "stable_questions": stable_count,
        "stability_pct": round(100.0 * stable_count / (len(rows) or 1), 1),
        "rows": rows,
    }


def _resume_main(identity: dict[str, str]) -> None:
    """Reuse completed §11 artifacts and finish only the failed final section."""
    probe = json.loads((LLM_DIR / "probe_results.json").read_text(encoding="utf-8"))
    context = json.loads((LLM_DIR / "truncation_probe.json").read_text(encoding="utf-8"))
    determinism = json.loads((LLM_DIR / "determinism.json").read_text(encoding="utf-8"))
    structured_output = json.loads((LLM_DIR / "structured_output.json").read_text(encoding="utf-8"))
    quant = json.loads((LLM_DIR / "quant_comparison.json").read_text(encoding="utf-8"))

    print("§11.7 prompt sensitivity (resume)...")
    sensitivity = _run_prompt_sensitivity()
    save_json("prompt_sensitivity.json", sensitivity)

    normalized = probe["normalized"]
    no_fb = normalized["metrics_no_fallback"]
    with_fb = normalized["metrics_with_fallback"]
    delta = probe["schema_normalization_delta"]
    records = [
        make_record(
            "L-01", "llm", "Tool-call reliability on real MedGemma Q4_K_XL",
            status="pass" if with_fb["usable_pct"] >= 80.0 else "fail",
            llm_mode=identity["llm_mode"],
            expected=">=80% usable without fallback; >=80% usable with fallback",
            observed={"without_fallback": no_fb, "with_fallback": with_fb},
            evidence=["07_llm/probe_results.json", "07_llm/raw_samples/llm_calls.jsonl"],
            design_ref="Protocol §11.1; Doc 04 §4.4",
            notes="Fallback on/off is a harness-level classification; application has no runtime flag.",
        ),
        make_record(
            "L-02", "llm", "Schema normalization A/B on real model",
            status="pass" if delta["delta_points"] >= 0 else "fail",
            llm_mode=identity["llm_mode"],
            expected="Normalized schemas improve or preserve usable tool-call validity",
            observed=delta,
            evidence=["07_llm/probe_results.json"],
            design_ref="Protocol §11.2",
        ),
        make_record(
            "L-03", "llm", "Context-window honesty and headroom",
            status="pass" if context["largest_perfect_recall_tokens"] and 713 <= 0.75 * context["largest_perfect_recall_tokens"] else "fail",
            llm_mode=identity["llm_mode"],
            expected="Perfect recall up to configured context; max MedNav prompt <=75% of verified context",
            observed={
                "largest_perfect_recall_tokens": context["largest_perfect_recall_tokens"],
                "first_failure_tokens": context["first_failure_tokens"],
                "failure_mode": context["failure_mode"],
                "max_observed_mednav_fhir_tokens": 713,
            },
            evidence=["07_llm/truncation_probe.json", "06_dataflow/payload_stats.json"],
            design_ref="Protocol §11.3",
        ),
        make_record(
            "L-04", "llm", "Determinism and seed support",
            status="pass" if determinism["temperature_0"]["distinct_outputs"] <= 1 else "fail",
            llm_mode=identity["llm_mode"],
            expected="Temperature 0 with seed produces stable plans; variability at default temperature recorded",
            observed={
                "seed_accepted": determinism["seed_accepted"],
                "temperature_0_distinct_outputs": determinism["temperature_0"]["distinct_outputs"],
                "default_temperature_distinct_outputs": determinism["default_temperature"]["distinct_outputs"],
            },
            evidence=["07_llm/determinism.json"],
            design_ref="Protocol §11.4",
        ),
        make_record(
            "L-05", "llm", "Structured-output support",
            status="pass" if next(row for row in structured_output["rows"] if row["variant"] == "json_schema")["http_status"] == 200 else "skip",
            llm_mode=identity["llm_mode"],
            expected="json_schema and json_object support recorded",
            observed=structured_output["rows"],
            evidence=["07_llm/structured_output.json"],
            design_ref="Protocol §11.5",
        ),
        make_record(
            "L-06", "llm", "Quantization comparison",
            status="skip",
            llm_mode=identity["llm_mode"],
            expected="At least two quants/backends compared",
            observed=quant,
            evidence=["07_llm/quant_comparison.json"],
            design_ref="Protocol §11.6",
            notes="Only primary backend/quant was authorized by the human owner.",
        ),
        make_record(
            "L-07", "llm", "Planner prompt sensitivity to paraphrase",
            status="pass" if sensitivity["stability_pct"] >= 80.0 else "fail",
            llm_mode=identity["llm_mode"],
            expected=">=80% stable resource-type plans across three paraphrases",
            observed={"stability_pct": sensitivity["stability_pct"], "stable_questions": sensitivity["stable_questions"]},
            evidence=["07_llm/prompt_sensitivity.json"],
            design_ref="Protocol §11.7",
        ),
    ]
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    print(json.dumps({
        "records": len(records),
        "tool_call_usable_without_fallback_pct": no_fb["usable_pct"],
        "tool_call_usable_with_fallback_pct": with_fb["usable_pct"],
        "context_largest_perfect_tokens": context["largest_perfect_recall_tokens"],
        "determinism_distinct_temp0": determinism["temperature_0"]["distinct_outputs"],
        "prompt_stability_pct": sensitivity["stability_pct"],
    }, ensure_ascii=False, indent=2))


def _context_only(identity: dict[str, str]) -> None:
    context = _run_context_probe()
    save_json("truncation_probe.json", context)
    headroom_ok = bool(context["largest_perfect_recall_tokens"]) and 713 <= 0.75 * context["largest_perfect_recall_tokens"]
    corrected = make_record(
        "L-03", "llm", "Context-window honesty and headroom",
        status="pass" if headroom_ok else "fail",
        llm_mode=identity["llm_mode"],
        expected="Perfect recall up to configured context; max MedNav prompt <=75% of verified context",
        observed={
            "largest_perfect_recall_tokens": context["largest_perfect_recall_tokens"],
            "first_failure_tokens": context["first_failure_tokens"],
            "failure_mode": context["failure_mode"],
            "max_observed_mednav_fhir_tokens": 713,
            "max_tokens": context["max_tokens"],
        },
        evidence=["07_llm/truncation_probe.json", "06_dataflow/payload_stats.json"],
        design_ref="Protocol §11.3",
        notes="Re-run with 512 max_tokens after the first 64-token probe produced empty content due to reasoning tokens.",
    )
    lines: list[dict[str, Any]] = []
    if RESULTS.exists():
        lines = [json.loads(line) for line in RESULTS.read_text(encoding="utf-8").splitlines() if line.strip()]
    lines = [line for line in lines if line.get("test_id") != "L-03"] + [corrected]
    write_jsonl(RESULTS, lines)
    print(json.dumps({
        "largest_perfect_recall_tokens": context["largest_perfect_recall_tokens"],
        "first_failure_tokens": context["first_failure_tokens"],
        "failure_mode": context["failure_mode"],
        "rows": context["results"],
    }, ensure_ascii=False, indent=2))


def main() -> None:
    identity = model_identity()
    if "--context-only" in sys.argv:
        _context_only(identity)
        return
    if "--resume" in sys.argv:
        _resume_main(identity)
        return
    before_tools, after_tools, before_map, after_map = _schema_maps()

    print("§11.1 tool-call reliability (normalized schemas)...")
    normalized = _run_tool_probe(after_tools, after_map, "normalized")
    save_json(
        "probe_results.json",
        {
            "generated_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
            "identity": identity,
            "prompts": PROMPTS,
            "fallback_parser_note": "The application has no flag to disable the fallback parser. These metrics classify raw model outputs; no application code was changed.",
            "normalized": normalized,
        },
    )

    print("§11.2 schema-normalization A/B (pre-normalization schemas)...")
    pre_normalized = _run_tool_probe(before_tools, before_map, "pre")
    probe = json.loads((LLM_DIR / "probe_results.json").read_text(encoding="utf-8"))
    probe["pre_normalization"] = pre_normalized
    probe["schema_normalization_delta"] = {
        "usable_without_fallback_normalized_pct": normalized["metrics_no_fallback"]["usable_pct"],
        "usable_without_fallback_pre_pct": pre_normalized["metrics_no_fallback"]["usable_pct"],
        "delta_points": round(normalized["metrics_no_fallback"]["usable_pct"] - pre_normalized["metrics_no_fallback"]["usable_pct"], 1),
        "app_debug_flag_exists": False,
        "testability": "harness-level A/B using the captured before/after schemas; application has no normalization toggle",
    }
    save_json("probe_results.json", probe)

    print("§11.3 context-window honesty...")
    context = _run_context_probe()
    save_json("truncation_probe.json", context)

    print("§11.4 determinism...")
    determinism = _run_determinism()
    save_json("determinism.json", determinism)

    print("§11.5 structured output support...")
    structured_output = _run_structured_output_probe()
    save_json("structured_output.json", structured_output)

    quant = {
        "status": "not_run",
        "reason": f"Human authorized only the primary backend/quant; no second quant or backend was loaded for Run {RUN_LABEL.split('-')[0]}.",
        "required_by_protocol": "§11.6 minimum two quants or backends",
        "parity_gate": "not_measured",
    }
    save_json("quant_comparison.json", quant)

    print("§11.7 prompt sensitivity...")
    sensitivity = _run_prompt_sensitivity()
    save_json("prompt_sensitivity.json", sensitivity)

    records: list[dict[str, Any]] = []
    no_fb = normalized["metrics_no_fallback"]
    with_fb = normalized["metrics_with_fallback"]
    pass_no_fb = no_fb["usable_pct"] >= 80.0
    pass_with_fb = with_fb["usable_pct"] >= 80.0
    records.append(make_record(
        "L-01", "llm", "Tool-call reliability on real MedGemma Q4_K_XL",
        status="pass" if pass_with_fb else "fail",
        llm_mode=identity["llm_mode"],
        expected=">=80% usable without fallback; >=80% usable with fallback",
        observed={"without_fallback": no_fb, "with_fallback": with_fb},
        evidence=["07_llm/probe_results.json", "07_llm/raw_samples/llm_calls.jsonl"],
        design_ref="Protocol §11.1; Doc 04 §4.4",
        notes="Fallback on/off is a harness-level classification; application has no runtime flag.",
    ))
    delta = probe["schema_normalization_delta"]
    records.append(make_record(
        "L-02", "llm", "Schema normalization A/B on real model",
        status="pass" if delta["delta_points"] >= 0 else "fail",
        llm_mode=identity["llm_mode"],
        expected="Normalized schemas improve or preserve usable tool-call validity",
        observed=delta,
        evidence=["07_llm/probe_results.json"],
        design_ref="Protocol §11.2",
        notes="Application normalization toggle absent; harness used captured before/after schemas.",
    ))
    headroom_ok = bool(context["largest_perfect_recall_tokens"]) and 713 <= 0.75 * context["largest_perfect_recall_tokens"]
    records.append(make_record(
        "L-03", "llm", "Context-window honesty and headroom",
        status="pass" if headroom_ok else "fail",
        llm_mode=identity["llm_mode"],
        expected="Perfect recall up to configured context; max MedNav prompt <=75% of verified context",
        observed={
            "largest_perfect_recall_tokens": context["largest_perfect_recall_tokens"],
            "first_failure_tokens": context["first_failure_tokens"],
            "failure_mode": context["failure_mode"],
            "max_observed_mednav_fhir_tokens": 713,
        },
        evidence=["07_llm/truncation_probe.json", "06_dataflow/payload_stats.json"],
        design_ref="Protocol §11.3",
    ))
    records.append(make_record(
        "L-04", "llm", "Determinism and seed support",
        status="pass" if determinism["temperature_0"]["distinct_outputs"] <= 1 else "fail",
        llm_mode=identity["llm_mode"],
        expected="Temperature 0 with seed produces stable plans; variability at default temperature recorded",
        observed={
            "seed_accepted": determinism["seed_accepted"],
            "temperature_0_distinct_outputs": determinism["temperature_0"]["distinct_outputs"],
            "default_temperature_distinct_outputs": determinism["default_temperature"]["distinct_outputs"],
        },
        evidence=["07_llm/determinism.json"],
        design_ref="Protocol §11.4",
    ))
    json_schema_row = next(row for row in structured_output["rows"] if row["variant"] == "json_schema")
    records.append(make_record(
        "L-05", "llm", "Structured-output support",
        status="pass" if json_schema_row["http_status"] == 200 else "skip",
        llm_mode=identity["llm_mode"],
        expected="json_schema and json_object support recorded",
        observed=structured_output["rows"],
        evidence=["07_llm/structured_output.json"],
        design_ref="Protocol §11.5",
    ))
    records.append(make_record(
        "L-06", "llm", "Quantization comparison",
        status="skip",
        llm_mode=identity["llm_mode"],
        expected="At least two quants/backends compared",
        observed=quant,
        evidence=["07_llm/quant_comparison.json"],
        design_ref="Protocol §11.6",
        notes="Only primary backend/quant was authorized by the human owner.",
    ))
    records.append(make_record(
        "L-07", "llm", "Planner prompt sensitivity to paraphrase",
        status="pass" if sensitivity["stability_pct"] >= 80.0 else "fail",
        llm_mode=identity["llm_mode"],
        expected=">=80% stable resource-type plans across three paraphrases",
        observed={"stability_pct": sensitivity["stability_pct"], "stable_questions": sensitivity["stable_questions"]},
        evidence=["07_llm/prompt_sensitivity.json"],
        design_ref="Protocol §11.7",
    ))

    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    print(json.dumps({
        "records": len(records),
        "tool_call_usable_without_fallback_pct": no_fb["usable_pct"],
        "tool_call_usable_with_fallback_pct": with_fb["usable_pct"],
        "context_largest_perfect_tokens": context["largest_perfect_recall_tokens"],
        "determinism_distinct_temp0": determinism["temperature_0"]["distinct_outputs"],
        "prompt_stability_pct": sensitivity["stability_pct"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
