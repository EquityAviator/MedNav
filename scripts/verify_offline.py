"""Offline verification for MedNav (P4-2).

Starts a real query and samples Windows TCP connections during the run,
asserting that the MedNav processes (frontend/backend/HAPI) open no
non-loopback connections. Also verifies configured endpoint URLs are loopback.

Usage:
    backend/.venv/Scripts/python.exe scripts/verify_offline.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import threading
import time
from datetime import datetime, timezone
from typing import Any

import httpx

PORTS = (3000, 8000, 8082)
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _netstat_lines() -> list[str]:
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _parse(line: str) -> dict[str, str] | None:
    parts = line.split()
    if len(parts) < 5:
        return None
    return {
        "proto": parts[0],
        "local": parts[1],
        "remote": parts[2],
        "state": parts[3],
        "pid": parts[4],
    }


def _host(address: str) -> str:
    return address.rsplit(":", 1)[0]


def _port(address: str) -> str:
    return address.rsplit(":", 1)[-1]


def _mednav_pids() -> set[str]:
    pids: set[str] = set()
    for line in _netstat_lines():
        row = _parse(line)
        if not row or row["state"].upper() != "LISTENING":
            continue
        if _port(row["local"]) in {str(p) for p in PORTS}:
            pids.add(row["pid"])
    return pids


def _violations(pids: set[str]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for line in _netstat_lines():
        row = _parse(line)
        if not row or row["state"].upper() != "ESTABLISHED":
            continue
        if row["pid"] not in pids:
            continue
        remote_host = _host(row["remote"])
        if remote_host not in LOOPBACK_HOSTS:
            found.append(row)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify MedNav runs without external TCP traffic")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--question", default="What was the latest HbA1c and its date?")
    parser.add_argument("--patient-id", default="pat-001")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    config = httpx.get(f"{args.base_url}/api/config", timeout=10).json()
    config_urls = [config.get("llm", {}).get("base_url", ""), config.get("fhir_base_url", "")]
    external_config = [
        url
        for url in config_urls
        if url and not any(host in url for host in ("127.0.0.1", "localhost", "[::1]"))
    ]

    pids = _mednav_pids()
    samples: list[dict[str, Any]] = []
    stop = threading.Event()

    def monitor() -> None:
        while not stop.is_set():
            samples.append({"at": time.time(), "violations": _violations(pids)})
            stop.wait(0.35)

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    started = time.perf_counter()
    query_error: str | None = None
    answer_state: str | None = None
    try:
        response = httpx.post(
            f"{args.base_url}/api/query",
            json={"patient_id": args.patient_id, "question": args.question},
            timeout=300,
        )
        if response.status_code == 200:
            answer_state = response.json().get("answer_state")
        else:
            query_error = f"HTTP {response.status_code}: {response.text[:200]}"
    except Exception as exc:  # noqa: BLE001
        query_error = f"{type(exc).__name__}: {exc}"
    finally:
        stop.set()
        thread.join(timeout=5)

    all_violations = [item for sample in samples for item in sample["violations"]]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "query": args.question,
        "answer_state": answer_state,
        "query_error": query_error,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "mednav_pids": sorted(pids),
        "samples": len(samples),
        "external_config_urls": external_config,
        "non_loopback_connections": all_violations,
        "verdict": (
            "PASS"
            if not external_config and not all_violations and query_error is None
            else "FAIL"
        ),
    }
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text)
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
