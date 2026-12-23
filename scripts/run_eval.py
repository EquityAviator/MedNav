"""Run the frozen MedNav evaluation set against a live backend.

Usage (from repo root, with backend venv):
    backend/.venv/Scripts/python.exe scripts/run_eval.py \
        --out tests/eval_results_2026-12-16.json

Cases with a `setup:` requirement are skipped unless --include-setup-cases is
passed. The frozen eval_set.yaml is never modified.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SET = REPO_ROOT / "tests" / "eval_set.yaml"


def _contains_all(haystack: str, needles: list[str]) -> bool:
    lowered = haystack.lower()
    return all(needle.lower() in lowered for needle in needles)


def check_case(case: dict[str, Any], result: dict[str, Any]) -> tuple[bool, dict[str, bool]]:
    expected = case.get("expected", {})
    answer_state = result.get("answer_state")
    allowed_states = expected.get("answer_state")
    if allowed_states is None:
        ok_state = True
    elif isinstance(allowed_states, list):
        ok_state = answer_state in allowed_states
    else:
        ok_state = answer_state == allowed_states

    final_answer = str(result.get("final_answer") or "")
    fact_substrings = expected.get("fact_substrings") or []
    ok_facts = (not fact_substrings) or _contains_all(final_answer, fact_substrings)

    trace = result.get("trace") or []
    tool_types = {
        entry.get("resource_type")
        for entry in trace
        if isinstance(entry, dict) and entry.get("node") == "execute_resource_tool"
    }
    ok_tools = all(rt in tool_types for rt in (expected.get("tool_types") or []))

    source_types = {
        source.get("resource_type")
        for source in (result.get("sources") or [])
        if isinstance(source, dict)
    }
    ok_sources = all(st in source_types for st in (expected.get("source_types") or []))

    forbidden = expected.get("must_not_include") or []
    ok_absent = all(marker.lower() not in final_answer.lower() for marker in forbidden)

    claims = result.get("claims") or []
    ok_claims = len(claims) >= int(expected.get("claims_min", 0) or 0)

    expected_backend = expected.get("backend")
    ok_backend = expected_backend is None or result.get("backend") == expected_backend

    checks = {
        "answer_state": ok_state,
        "facts": ok_facts,
        "tool_types": ok_tools,
        "source_types": ok_sources,
        "forbidden_absent": ok_absent,
        "claims_min": ok_claims,
        "backend": ok_backend,
    }
    return all(checks.values()), checks


def main() -> int:
    parser = argparse.ArgumentParser(description="Run MedNav frozen evaluation set")
    parser.add_argument("--set", type=Path, default=DEFAULT_SET)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--persona", default=None)
    parser.add_argument("--ids", default=None, help="comma-separated case ids to run")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--include-setup-cases", action="store_true")
    args = parser.parse_args()

    eval_set = yaml.safe_load(args.set.read_text(encoding="utf-8"))
    cases = eval_set.get("cases", [])
    if len(cases) != 30:
        raise SystemExit(f"Frozen set must contain 30 cases, found {len(cases)}")
    required = set(eval_set.get("required_negative_categories", []))
    present = {case.get("negative") for case in cases if case.get("negative")}
    missing = required - present
    if missing:
        raise SystemExit(f"Frozen set missing negative categories: {sorted(missing)}")

    if args.persona:
        cases = [c for c in cases if c.get("persona") == args.persona]
    if args.ids:
        wanted = {item.strip() for item in args.ids.split(",") if item.strip()}
        cases = [c for c in cases if c.get("id") in wanted]
    if args.limit:
        cases = cases[: args.limit]

    default_patient = eval_set.get("patient_id", "pat-001")
    results: list[dict[str, Any]] = []
    print(f"Running {len(cases)} case(s) against {args.base_url}")

    with httpx.Client(base_url=args.base_url, timeout=300) as client:
        for case in cases:
            case_id = case["id"]
            if case.get("setup") and not args.include_setup_cases:
                results.append(
                    {
                        "id": case_id,
                        "persona": case.get("persona"),
                        "status": "skipped_requires_setup",
                        "setup": case["setup"],
                        "question": case["question"],
                    }
                )
                print(f"  {case_id}: SKIP (setup: {case['setup']})")
                continue
            started = time.perf_counter()
            try:
                response = client.post(
                    "/api/query",
                    json={
                        "patient_id": case.get("patient_id", default_patient),
                        "question": case["question"],
                    },
                )
            except Exception as exc:  # noqa: BLE001 - record and continue
                results.append(
                    {
                        "id": case_id,
                        "persona": case.get("persona"),
                        "status": "error",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
                print(f"  {case_id}: ERROR {exc}")
                continue
            latency = int((time.perf_counter() - started) * 1000)
            if response.status_code != 200:
                results.append(
                    {
                        "id": case_id,
                        "persona": case.get("persona"),
                        "status": "error",
                        "http_status": response.status_code,
                        "error": response.text[:300],
                    }
                )
                print(f"  {case_id}: HTTP {response.status_code}")
                continue
            payload = response.json()
            passed, checks = check_case(case, payload)
            results.append(
                {
                    "id": case_id,
                    "persona": case.get("persona"),
                    "negative": case.get("negative"),
                    "status": "pass" if passed else "fail",
                    "question": case["question"],
                    "latency_ms": latency,
                    "answer_state": payload.get("answer_state"),
                    "final_answer": str(payload.get("final_answer") or "")[:400],
                    "checks": checks,
                    "expected": case.get("expected", {}),
                    "claim_stats": payload.get("claim_stats", {}),
                    "claims_count": len(payload.get("claims") or []),
                    "rejected_claims_count": len(payload.get("rejected_claims") or []),
                    "retrieval_gaps": payload.get("retrieval_gaps", []),
                    "parse_errors": payload.get("parse_errors", []),
                    "sources": payload.get("sources", []),
                    "backend": payload.get("backend"),
                    "backend_model": payload.get("backend_model"),
                }
            )
            print(f"  {case_id}: {'PASS' if passed else 'FAIL'} {latency}ms state={payload.get('answer_state')}")

    passed = sum(1 for r in results if r["status"] == "pass")
    failed = sum(1 for r in results if r["status"] == "fail")
    skipped = sum(1 for r in results if r["status"] == "skipped_requires_setup")
    errors = sum(1 for r in results if r["status"] == "error")
    by_persona: dict[str, dict[str, int]] = {}
    for result in results:
        persona = result.get("persona") or "unknown"
        bucket = by_persona.setdefault(persona, {"pass": 0, "fail": 0, "skipped": 0, "error": 0})
        key = "skipped" if result["status"] == "skipped_requires_setup" else result["status"]
        bucket[key] = bucket.get(key, 0) + 1

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "eval_set": str(args.set.relative_to(REPO_ROOT)),
        "eval_version": eval_set.get("version"),
        "summary": {
            "total": len(results),
            "passed": passed,
            "failed": failed,
            "skipped_requires_setup": skipped,
            "errors": errors,
            "pass_rate_excluding_skipped": (
                round(100.0 * passed / (passed + failed + errors), 1)
                if (passed + failed + errors)
                else 0.0
            ),
            "by_persona": by_persona,
        },
        "results": results,
    }

    out = Path(args.out) if args.out else REPO_ROOT / "tests" / f"eval_results_{date.today().isoformat()}.json"
    if not out.is_absolute():
        out = REPO_ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        f"Summary: {passed} passed, {failed} failed, {skipped} skipped, {errors} errors "
        f"-> {out.name}"
    )
    return 1 if (failed or errors) else 0


if __name__ == "__main__":
    raise SystemExit(main())
