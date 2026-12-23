"""Run one MedNav query with the scripted fake LLM and capture SSE evidence."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_runtime import fake_runtime, http_json  # noqa: E402
from result_records import MEDNAV_API_BASE, BUNDLE, utc_now, write_json  # noqa: E402


def reset_fake(port: int) -> None:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/__admin/reset",
        data=b"{}",
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            response.read()
    except urllib.error.URLError:
        pass


def stream_query(api_base: str, patient_id: str, question: str, timeout: int = 180) -> dict[str, Any]:
    payload = json.dumps({"patient_id": patient_id, "question": question}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{api_base}/api/query/stream",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
    )
    started = time.perf_counter()
    events: list[dict[str, Any]] = []
    result: dict[str, Any] | None = None
    status = 0
    content_type = ""
    sse_id_lines = 0
    sse_comment_lines = 0
    with urllib.request.urlopen(request, timeout=timeout) as response:
        status = response.status
        content_type = response.headers.get("Content-Type", "")
        buffer = ""
        while True:
            chunk = response.read(4096)
            if not chunk:
                break
            buffer += chunk.decode("utf-8", errors="replace")
            while "\n\n" in buffer:
                frame, buffer = buffer.split("\n\n", 1)
                sse_id_lines += sum(1 for line in frame.splitlines() if line.startswith("id:"))
                sse_comment_lines += sum(1 for line in frame.splitlines() if line.startswith(":"))
                data_lines = [line[5:].strip() for line in frame.splitlines() if line.startswith("data:")]
                if not data_lines:
                    continue
                try:
                    event = json.loads("\n".join(data_lines))
                except json.JSONDecodeError:
                    continue
                events.append(event)
                if event.get("type") == "result":
                    result = event
    return {
        "http_status": status,
        "content_type": content_type,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "events": events,
        "result": result,
        "sse_id_lines": sse_id_lines,
        "sse_comment_lines": sse_comment_lines,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--script", required=True)
    parser.add_argument("--patient-id", default="pat-001")
    parser.add_argument("--question", default="What was the latest HbA1c and its date?")
    parser.add_argument("--output-prefix", required=True)
    parser.add_argument("--api-base", default=f"{MEDNAV_API_BASE}")
    parser.add_argument("--llm-port", type=int, default=1235)
    parser.add_argument("--fhir-proxy-port", type=int, default=8083)
    parser.add_argument("--no-fhir-proxy", action="store_true")
    args = parser.parse_args()

    started = utc_now()
    with fake_runtime(
        script_name=args.script if Path(args.script).is_absolute() else str(args.script),
        llm_port=args.llm_port,
        fhir_proxy_port=args.fhir_proxy_port,
        api_base=args.api_base,
        use_fhir_proxy=not args.no_fhir_proxy,
    ) as runtime:
        reset_fake(args.llm_port)
        stream = stream_query(args.api_base, args.patient_id, args.question)
        request_log = BUNDLE / "06_dataflow" / "wire_trace" / "fake_llm_requests.jsonl"
        stream["fake_llm_request_count"] = len(request_log.read_text(encoding="utf-8").splitlines()) if request_log.exists() else 0

    prefix = Path(args.output_prefix)
    if not prefix.is_absolute():
        prefix = BUNDLE / prefix
    prefix.parent.mkdir(parents=True, exist_ok=True)
    write_json(prefix.with_suffix(".stream.json"), {
        "started_at": started,
        "completed_at": utc_now(),
        "patient_id": args.patient_id,
        "question": args.question,
        "llm_mode": "fake",
        **stream,
    })
    result = stream.get("result") or {}
    print(json.dumps({
        "output": str(prefix.with_suffix(".stream.json")).replace("\\", "/"),
        "http_status": stream["http_status"],
        "answer_state": result.get("answer_state"),
        "events": len(stream["events"]),
        "fake_llm_requests": stream["fake_llm_request_count"],
        "duration_ms": stream["duration_ms"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
