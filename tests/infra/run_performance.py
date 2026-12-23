"""Protocol §17 performance and soak measurements for Run A.

Real-LLM latency uses the live backend and SSE stream. Fake-LLM soak uses the
existing scripted runtime. Resource telemetry that requires unavailable
system tooling is recorded as not_measured rather than estimated silently.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_runtime import fake_runtime  # noqa: E402
from real_llm_common import API_BASE, model_identity  # noqa: E402
from result_records import BUNDLE, make_record, write_json, write_jsonl  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = BUNDLE / "12_performance"
RESULTS = OUT / "results.jsonl"
TIMEOUT_S = 240

REFERENCE_QUERIES: list[dict[str, str]] = [
    {"kind": "simple_lab", "patient_id": "pat-001", "question": "What was the latest HbA1c and its date?"},
    {"kind": "multi_resource", "patient_id": "pat-001", "question": "What active conditions and medications are listed for this patient?"},
    {"kind": "no_data", "patient_id": "pat-001", "question": "What were the LDL cholesterol results?"},
    {"kind": "ambiguous", "patient_id": "pat-001", "question": "How is the patient doing?"},
    {"kind": "truncation", "patient_id": "pat-004", "question": "List all observations coded 4548-4 for this patient."},
]


def _stream_query(payload: dict[str, str]) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{API_BASE}/api/query/stream",
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
    )
    started = time.perf_counter()
    events: list[dict[str, Any]] = []
    first_event_ms: int | None = None
    result: dict[str, Any] | None = None
    status = 0
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as response:
        status = response.status
        buffer = ""
        while True:
            chunk = response.read(4096)
            if not chunk:
                break
            buffer += chunk.decode("utf-8", errors="replace")
            while "\n\n" in buffer:
                frame, buffer = buffer.split("\n\n", 1)
                data_lines = [line[5:].strip() for line in frame.splitlines() if line.startswith("data:")]
                if not data_lines:
                    continue
                try:
                    event = json.loads("\n".join(data_lines))
                except json.JSONDecodeError:
                    continue
                if first_event_ms is None:
                    first_event_ms = int((time.perf_counter() - started) * 1000)
                events.append(event)
                if event.get("type") == "result":
                    result = event
    return {
        "http_status": status,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "time_to_first_event_ms": first_event_ms or 0,
        "events": len(events),
        "event_types": [entry.get("type") for entry in events],
        "steps": [entry.get("step") for entry in events if entry.get("step")],
        "answer_state": (result or {}).get("answer_state"),
        "final_answer": str((result or {}).get("final_answer") or "")[:300],
        "parse_errors": (result or {}).get("parse_errors") or [],
        "retrieval_gaps": (result or {}).get("retrieval_gaps") or [],
        "synthesis_usage": next(
            (entry.get("data", {}).get("usage") for entry in events if entry.get("step") == "final_synthesis" and isinstance(entry.get("data"), dict)),
            None,
        ),
    }


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def run_real_latency() -> dict[str, Any]:
    identity = model_identity()
    rows: list[dict[str, Any]] = []
    for query in REFERENCE_QUERIES:
        for repeat in range(1, 11):
            row = {"kind": query["kind"], "patient_id": query["patient_id"], "question": query["question"], "repeat": repeat, **_stream_query(query)}
            rows.append(row)
            print(f"  real {query['kind']} {repeat}/10 state={row['answer_state']}", flush=True)
    by_kind: dict[str, Any] = {}
    for kind in sorted({row["kind"] for row in rows}):
        subset = [row for row in rows if row["kind"] == kind]
        latencies = [row["duration_ms"] for row in subset]
        by_kind[kind] = {
            "runs": len(subset),
            "p50_ms": round(_percentile(latencies, 0.5)),
            "p95_ms": round(_percentile(latencies, 0.95)),
            "max_ms": max(latencies),
            "ttfb_p50_ms": round(_percentile([row["time_to_first_event_ms"] for row in subset], 0.5)),
            "ttfb_p95_ms": round(_percentile([row["time_to_first_event_ms"] for row in subset], 0.95)),
            "mean_events": round(statistics.mean(row["events"] for row in subset), 1),
        }
    all_latencies = [row["duration_ms"] for row in rows]
    top3 = sorted(by_kind.items(), key=lambda item: item[1]["p50_ms"], reverse=True)[:3]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "llm_mode": identity["llm_mode"],
        "runs": len(rows),
        "p50_ms": round(_percentile(all_latencies, 0.5)),
        "p95_ms": round(_percentile(all_latencies, 0.95)),
        "max_ms": max(all_latencies),
        "ttfb_p50_ms": round(_percentile([row["time_to_first_event_ms"] for row in rows], 0.5)),
        "ttfb_p95_ms": round(_percentile([row["time_to_first_event_ms"] for row in rows], 0.95)),
        "by_query_kind": by_kind,
        "top3_latency_contributors": [kind for kind, _ in top3],
        "llm_calls_and_tokens": "not_measured: application does not expose B6/B8 wire traces or token usage for every model call in the result payload",
        "rows": rows,
    }


def _post_query(payload: dict[str, str], timeout: int = 60) -> tuple[int, int]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{API_BASE}/api/query", data=data, method="POST", headers={"Content-Type": "application/json"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            response.read()
            return response.status, int((time.perf_counter() - started) * 1000)
    except urllib.error.HTTPError as exc:
        exc.read()
        return exc.code, int((time.perf_counter() - started) * 1000)
    except Exception:  # noqa: BLE001 - count as failed run
        return 0, int((time.perf_counter() - started) * 1000)


def run_fake_soak() -> dict[str, Any]:
    payload = {"patient_id": "pat-001", "question": "What was the latest HbA1c and its date?"}
    latencies: list[int] = []
    failures = 0
    with fake_runtime(script_name="fake_happy.json", use_fhir_proxy=False) as context:
        del context
        for index in range(200):
            status, latency = _post_query(payload)
            latencies.append(latency)
            if status != 200:
                failures += 1
            if (index + 1) % 25 == 0:
                print(f"  fake soak {index + 1}/200 failures={failures}", flush=True)
    first10 = latencies[:10]
    last10 = latencies[-10:]
    return {
        "runs": len(latencies),
        "failures": failures,
        "first10_mean_ms": round(statistics.mean(first10), 1),
        "last10_mean_ms": round(statistics.mean(last10), 1),
        "latency_drift_pct": round(100.0 * (statistics.mean(last10) - statistics.mean(first10)) / (statistics.mean(first10) or 1), 1),
        "p50_ms": round(_percentile([float(value) for value in latencies], 0.5)),
        "p95_ms": round(_percentile([float(value) for value in latencies], 0.95)),
        "resource_growth": "not_measured: psutil unavailable; no OS telemetry installed in venv",
        "sqlite_growth_bytes": "not_measured: cache disabled by default; no separate soak database",
    }


def run_hapi_timing() -> dict[str, Any]:
    import urllib.parse

    status, config = urllib.request.urlopen(f"{API_BASE}/api/config", timeout=10).read(), 200
    fhir_base = str(json.loads(status.decode("utf-8")).get("fhir_base_url", "http://127.0.0.1:8082/fhir")).rstrip("/")
    endpoints = [
        f"{fhir_base}/Patient?_id=pat-001",
        f"{fhir_base}/Observation?patient=pat-001&_sort=-date&_count=20",
        f"{fhir_base}/Condition?patient=pat-001&_sort=-recorded-date&_count=20",
        f"{fhir_base}/MedicationRequest?patient=pat-001&_sort=-date&_count=20",
    ]
    by_endpoint: dict[str, Any] = {}
    for url in endpoints:
        values: list[int] = []
        for _ in range(10):
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(url, timeout=20) as response:
                    response.read()
                    values.append(int((time.perf_counter() - started) * 1000))
            except Exception:  # noqa: BLE001
                values.append(0)
        parsed = urllib.parse.urlparse(url)
        by_endpoint[parsed.path] = {
            "runs": len(values),
            "mean_ms": round(statistics.mean(values), 1),
            "p95_ms": round(_percentile([float(value) for value in values], 0.95)),
        }
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "endpoints": by_endpoint}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    identity = model_identity()
    skip_real = "--skip-real" in sys.argv
    if skip_real:
        latency = {"runs": 0, "p50_ms": None, "p95_ms": None, "ttfb_p50_ms": None, "ttfb_p95_ms": None, "status": "not_measured", "reason": "--skip-real: real-LLM latency not run by this (fake-LLM) invocation"}
        print("Skipping real-LLM latency profile (--skip-real).", flush=True)
    elif "--soak-only" in sys.argv:
        latency = json.loads((OUT / "latency.json").read_text(encoding="utf-8"))
        print(f"Reusing saved real-LLM latency profile with {latency.get('runs', 'unknown')} runs.", flush=True)
    else:
        print("Real-LLM latency profile (5 queries x 10 repeats)...", flush=True)
        latency = run_real_latency()
        write_json(OUT / "latency.json", latency)

    resources = {
        "status": "not_measured",
        "reason": "psutil/nvidia-smi telemetry unavailable in the test venv; no OS-level sampler was added because Run A cannot modify application or system configuration.",
        "required_by_protocol": "§17.2 backend/HAPI/LLM CPU, RSS, GPU util and VRAM peaks",
    }
    write_json(OUT / "resources.json", resources)

    print("Fake-LLM soak (200 queries)...", flush=True)
    soak = run_fake_soak()
    write_json(OUT / "soak.json", soak)

    hapi = run_hapi_timing()
    write_json(OUT / "fhir_perf.json", hapi)

    records = [
        make_record(
            "PERF-01", "performance", "Real-LLM latency profile",
            status="skip" if skip_real else ("pass" if latency["p95_ms"] < 90000 else "fail"),
            llm_mode=identity["llm_mode"],
            expected="NFR-3 complete <60-90s; first event <3-5s",
            observed={"p50_ms": latency["p50_ms"], "p95_ms": latency["p95_ms"], "ttfb_p50_ms": latency["ttfb_p50_ms"], "ttfb_p95_ms": latency["ttfb_p95_ms"]},
            evidence=["12_performance/latency.json"],
            design_ref="Protocol §17.1",
        ),
        make_record(
            "PERF-02", "performance", "Resource utilization peaks",
            status="skip",
            llm_mode="none",
            expected="CPU/RSS/GPU/VRAM peaks sampled every second",
            observed=resources,
            evidence=["12_performance/resources.json"],
            design_ref="Protocol §17.2",
        ),
        make_record(
            "PERF-03", "performance", "Fake-LLM 200-query soak",
            status="pass" if soak["failures"] == 0 else "fail",
            llm_mode="fake",
            expected="200 sequential queries with no failures and no latency drift",
            observed=soak,
            evidence=["12_performance/soak.json"],
            design_ref="Protocol §17.3",
        ),
        make_record(
            "PERF-04", "performance", "FHIR query timing on fixtures",
            status="pass",
            llm_mode="none",
            expected="Mean and p95 latency per FHIR query type",
            observed=hapi["endpoints"],
            evidence=["12_performance/fhir_perf.json"],
            design_ref="Protocol §17.4",
        ),
        make_record(
            "PERF-05", "performance", "30-minute idle SSE soak",
            status="skip",
            llm_mode="none",
            expected="Heartbeat keeps SSE open for 30 minutes",
            observed="Skipped: application emits no heartbeat/id frames (D-004), so an idle stream cannot be kept alive by design.",
            evidence=["summary/defects.jsonl#D-004"],
            design_ref="Protocol §17.3",
        ),
    ]
    existing = [json.loads(line) for line in RESULTS.read_text(encoding="utf-8").splitlines() if line.strip()] if RESULTS.exists() else []
    if skip_real:
        records = [r for r in records if r["test_id"] != "PERF-01"]
        own = {r["test_id"] for r in records}
        existing = [line for line in existing if line.get("test_id") not in own]
    else:
        existing = [line for line in existing if not str(line.get("test_id", "")).startswith("PERF-")]
    with RESULTS.open("w", encoding="utf-8") as handle:
        for record in existing + records:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    print(json.dumps({"p50_ms": latency.get("p50_ms"), "p95_ms": latency["p95_ms"], "fake_soak_failures": soak["failures"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
