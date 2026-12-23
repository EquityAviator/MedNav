"""Load synthetic fixture bundles into a local HAPI FHIR endpoint.

Idempotent PUT by resource type/id, then counts are verified against the
independent oracle. Test infrastructure only.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import BUNDLE, utc_now, write_json  # noqa: E402
from synthea_oracle import fixture_paths, resource_counts  # noqa: E402


def request_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/fhir+json")
    if data is not None:
        req.add_header("Content-Type", "application/fhir+json")
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            body = response.read().decode("utf-8", errors="replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        status = exc.code
    except urllib.error.URLError as exc:
        return 0, {"error": str(exc.reason)}
    try:
        parsed = json.loads(body) if body else {}
    except json.JSONDecodeError:
        parsed = {"raw": body[:500]}
    return status, parsed


def put_resources(base_url: str) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    results: list[dict[str, Any]] = []
    patient_ids: list[tuple[str, str]] = []
    for path in fixture_paths():
        if "tests/fixtures" not in path.as_posix().replace("\\", "/"):
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        for entry in payload.get("entry", []):
            resource = entry.get("resource", {})
            rtype = resource.get("resourceType")
            rid = resource.get("id")
            if not rtype or not rid:
                continue
            if rtype == "Patient":
                patient_ids.append((str(rid), path.name))
            status, response = request_json(
                f"{base_url.rstrip('/')}/{rtype}/{rid}",
                method="PUT",
                payload=resource,
            )
            results.append({
                "fixture": path.name,
                "resource": f"{rtype}/{rid}",
                "status": status,
                "ok": 200 <= status < 300,
                "response_excerpt": str(response.get("resourceType", response.get("error", "")))[:120],
            })
    return results, patient_ids


def observed_count(base_url: str, patient_id: str, resource_type: str) -> int | None:
    if resource_type == "Patient":
        url = f"{base_url.rstrip('/')}/Patient?_id={patient_id}&_summary=count"
    else:
        url = f"{base_url.rstrip('/')}/{resource_type}?patient={patient_id}&_summary=count"
    status, payload = request_json(url)
    if status != 200 or not isinstance(payload, dict):
        return None
    total = payload.get("total")
    if isinstance(total, int):
        return total
    entries = payload.get("entry")
    return len(entries) if isinstance(entries, list) else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8082/fhir")
    parser.add_argument("--evidence", default=str(BUNDLE / "05_integration" / "fixture_load.json"))
    args = parser.parse_args()

    started = utc_now()
    put_results, patient_entries = put_resources(args.base_url)
    expected = {pid: resource_counts(pid) for pid, _ in patient_entries}
    observed: dict[str, dict[str, int | None]] = {}
    mismatches: list[str] = []
    for pid in expected:
        observed[pid] = {}
        for rtype, count in expected[pid].items():
            actual = observed_count(args.base_url, pid, rtype)
            observed[pid][rtype] = actual
            if actual != count:
                mismatches.append(f"{pid}/{rtype}: expected {count}, observed {actual}")

    failures = [r for r in put_results if not r["ok"]]
    summary = {
        "started_at": started,
        "completed_at": utc_now(),
        "base_url": args.base_url,
        "fixture_files": sorted({r["fixture"] for r in put_results}),
        "resources_put": len(put_results),
        "put_failures": failures,
        "expected_counts": expected,
        "observed_counts": observed,
        "mismatches": mismatches,
        "verdict": "pass" if not failures and not mismatches else "fail",
    }
    write_json(args.evidence, summary)
    print(json.dumps({
        "verdict": summary["verdict"],
        "resources_put": len(put_results),
        "put_failures": len(failures),
        "mismatches": len(mismatches),
        "evidence": args.evidence,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
