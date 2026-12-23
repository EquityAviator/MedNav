"""Run tests/hybrid_eval_set.yaml against a live backend over SSE (hybrid H1).

Records, per case: pass/fail of each check, who wrote the answer (MedGemma or
code fallback), time to the code draft and time to the final answer.

Usage: python tests/infra/run_hybrid_eval.py <output_dir> [--base http://127.0.0.1:8000] [--repeats 1]
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path
from statistics import median

import yaml

ROOT = Path(__file__).resolve().parents[2]


def stream_query(base: str, patient_id: str, question: str, timeout: float = 300) -> dict:
    req = urllib.request.Request(
        f"{base}/api/query/stream",
        data=json.dumps({"patient_id": patient_id, "question": question}).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    started = time.perf_counter()
    draft_ms = None
    result = None
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8").rstrip("\n")
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            if draft_ms is None and event.get("type") == "flow" and (event.get("data") or {}).get("draft_answer"):
                draft_ms = int((time.perf_counter() - started) * 1000)
            if event.get("type") == "result":
                result = event
                break
    return {"result": result or {}, "draft_ms": draft_ms, "total_ms": int((time.perf_counter() - started) * 1000)}


def check(case: dict, result: dict) -> list[str]:
    expect = case.get("expect") or {}
    answer = str(result.get("final_answer") or "")
    low = answer.lower()
    failures: list[str] = []
    if expect.get("answer_state") and result.get("answer_state") != expect["answer_state"]:
        failures.append(f"answer_state {result.get('answer_state')} != {expect['answer_state']}")
    for text in expect.get("contains_all") or []:
        if text.lower() not in low:
            failures.append(f"missing {text!r}")
    any_of = expect.get("contains_any") or []
    if any_of and not any(t.lower() in low for t in any_of):
        failures.append(f"none of {any_of!r}")
    for text in expect.get("contains_none") or []:
        if text.lower() in low:
            failures.append(f"must not contain {text!r}")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    cases = yaml.safe_load((ROOT / "tests" / "hybrid_eval_set.yaml").read_text(encoding="utf-8"))["cases"]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    rows = []
    for case in cases:
        for repeat in range(1, args.repeats + 1):
            run = stream_query(args.base, case["patient_id"], case["question"])
            result = run["result"]
            failures = check(case, result)
            row = {
                "id": case["id"], "repeat": repeat, "category": case["category"], "question": case["question"],
                "passed": not failures, "failures": failures,
                "answer_state": result.get("answer_state"), "answer_source": result.get("answer_source"),
                "draft_ms": run["draft_ms"], "total_ms": run["total_ms"],
                "answer": result.get("final_answer"), "draft_answer": result.get("draft_answer"),
                "rejected": len(result.get("rejected_claims") or []),
            }
            rows.append(row)
            (out / f"{case['id']}_r{repeat}.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
            print(json.dumps({k: row[k] for k in ("id", "passed", "answer_source", "draft_ms", "total_ms", "failures")}), flush=True)

    passed = sum(r["passed"] for r in rows)
    totals = [r["total_ms"] for r in rows]
    drafts = [r["draft_ms"] for r in rows if r["draft_ms"] is not None]
    sources: dict[str, int] = {}
    for r in rows:
        sources[str(r["answer_source"])] = sources.get(str(r["answer_source"]), 0) + 1
    summary = {
        "passed": passed, "runs": len(rows),
        "by_category": {c: f"{sum(r['passed'] for r in rows if r['category'] == c)}/"
                           f"{sum(1 for r in rows if r['category'] == c)}" for c in dict.fromkeys(r["category"] for r in rows)},
        "answer_source": sources,
        "total_ms_p50": median(totals) if totals else None, "total_ms_max": max(totals) if totals else None,
        "draft_ms_p50": median(drafts) if drafts else None, "drafts": len(drafts),
    }
    (out / "summary.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
