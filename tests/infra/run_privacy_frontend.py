"""Capture privacy and frontend smoke evidence for Run A."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_runtime import http_json  # noqa: E402
from result_records import MEDNAV_API_BASE, BUNDLE, ROOT, make_record, redact, utc_now, write_json, write_jsonl  # noqa: E402

PRIV = BUNDLE / "10_privacy"
FRONT = BUNDLE / "11_frontend"


def options_headers(url: str, origin: str) -> dict[str, str]:
    request = urllib.request.Request(url, method="OPTIONS")
    request.add_header("Origin", origin)
    request.add_header("Access-Control-Request-Method", "GET")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return {k.lower(): v for k, v in response.getheaders()}
    except urllib.error.HTTPError as exc:
        return {k.lower(): v for k, v in exc.headers.items()}
    except urllib.error.URLError as exc:
        return {"error": str(exc.reason)}


def main() -> None:
    for folder in (PRIV, FRONT, PRIV / "network_capture", FRONT / "a11y"):
        folder.mkdir(parents=True, exist_ok=True)

    priv_records: list[dict[str, Any]] = []
    front_records: list[dict[str, Any]] = []

    # P-04 bind addresses.
    netstat = shutil.which("netstat")
    listen: list[str] = []
    if netstat:
        result = subprocess.run([netstat, "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=60, check=False)
        listen = [line.strip() for line in result.stdout.splitlines() if "LISTENING" in line]
    (PRIV / "bind_check.txt").write_text(redact("\n".join(listen)), encoding="utf-8")
    ports = {3000: "frontend", 8000: "backend", 8082: "hapi", 1234: "lm_studio", 5432: "postgres"}
    api_port = urllib.parse.urlparse(MEDNAV_API_BASE).port
    if api_port and api_port not in ports:
        ports[api_port] = "backend_under_test"
    binds: dict[str, list[str]] = {}
    for port, name in ports.items():
        binds[name] = [line for line in listen if re.search(rf"[:.]{port}\s", line)]
    priv_records.append(make_record(
        "P-04", "privacy", "Loopback bind check", status="pass" if all(any("127.0.0.1" in line for line in lines) for lines in binds.values() if lines) else "fail",
        llm_mode="none", expected="Backend/frontend bound to 127.0.0.1", observed={k: v[:2] for k, v in binds.items()},
        evidence=["10_privacy/bind_check.txt"], design_ref="Protocol §15 P-04",
    ))

    # P-05 CORS.
    evil = options_headers(f"{MEDNAV_API_BASE}/api/config", "http://evil.example")
    null = options_headers(f"{MEDNAV_API_BASE}/api/config", "null")
    good = options_headers(f"{MEDNAV_API_BASE}/api/config", "http://127.0.0.1:3000")
    cors = {"evil": evil, "null": null, "frontend": good}
    write_json(PRIV / "cors_check.json", cors)
    allowed_evil = evil.get("access-control-allow-origin", "")
    allowed_null = null.get("access-control-allow-origin", "")
    allowed_good = good.get("access-control-allow-origin", "")
    priv_records.append(make_record(
        "P-05", "privacy", "CORS preflight", status="pass" if allowed_evil in ("", "null") and allowed_null in ("", "null") and allowed_good == "http://127.0.0.1:3000" else "fail",
        llm_mode="none", expected="Only frontend origin allowed", observed={"evil": allowed_evil, "null": allowed_null, "frontend": allowed_good},
        evidence=["10_privacy/cors_check.json"], design_ref="Protocol §15 P-05",
    ))

    # P-07/P-08 guards. Read config before and after to prove no mutation.
    before = http_json(f"{MEDNAV_API_BASE}/api/config")[1]
    remote_llm = http_json(f"{MEDNAV_API_BASE}/api/config", method="PUT", payload={"llm": {"base_url": "https://example.com/v1", "model": "x"}})
    ssrf_fhir = http_json(f"{MEDNAV_API_BASE}/api/config", method="PUT", payload={"fhir_base_url": "http://169.254.169.254/"})
    file_llm = http_json(f"{MEDNAV_API_BASE}/api/config", method="PUT", payload={"llm": {"base_url": "file:///etc/passwd", "model": "x"}})
    after = http_json(f"{MEDNAV_API_BASE}/api/config")[1]
    guards = {
        "remote_llm": remote_llm,
        "ssrf_fhir": ssrf_fhir,
        "file_llm": file_llm,
        "config_unchanged": before.get("llm", {}).get("base_url") == after.get("llm", {}).get("base_url") and before.get("fhir_base_url") == after.get("fhir_base_url"),
    }
    write_json(PRIV / "remote_guard_check.json", guards)
    priv_records.append(make_record(
        "P-07", "privacy", "Remote LLM URL guard", status="pass" if remote_llm[0] >= 400 and guards["config_unchanged"] else "fail",
        llm_mode="none", expected="Non-loopback base_url blocked", observed={"status": remote_llm[0], "detail": str(remote_llm[1])[:200], "config_unchanged": guards["config_unchanged"]},
        evidence=["10_privacy/remote_guard_check.json"], design_ref="Protocol §15 P-07",
    ))
    priv_records.append(make_record(
        "P-08", "privacy", "SSRF URL guard", status="pass" if ssrf_fhir[0] >= 400 and file_llm[0] >= 400 else "fail",
        llm_mode="none", expected="Metadata/file URLs rejected", observed={"fhir_metadata_status": ssrf_fhir[0], "file_url_status": file_llm[0]},
        evidence=["10_privacy/remote_guard_check.json"], design_ref="Protocol §15 P-08",
    ))

    # P-09 log/key scan.
    secret_scan = json.loads((BUNDLE / "02_static" / "S-07_secret_scan.json").read_text(encoding="utf-8"))
    priv_records.append(make_record(
        "P-09", "privacy", "API key absent from logs/traces", status="pass" if secret_scan.get("count", 0) == 0 else "fail",
        llm_mode="none", expected="0 key findings", observed={"findings": secret_scan.get("count", 0)},
        evidence=["02_static/S-07_secret_scan.json"], design_ref="Protocol §15 P-09",
    ))

    # P-10 at-rest inventory.
    inventory: list[dict[str, Any]] = []
    for base in (ROOT / "data", BUNDLE / "00_env", BUNDLE / "06_dataflow", BUNDLE / "11_frontend"):
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            inventory.append({
                "path": path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path),
                "bytes": path.stat().st_size,
                "encrypted": False,
                "contains_synthetic_patient_data": any(token in path.as_posix() for token in ("stream.json", "wire_trace", "dataflow", "export_sample")),
            })
    write_json(PRIV / "at_rest_inventory.json", {"generated_at": utc_now(), "files": inventory, "note": "No encryption at rest; local loopback-only workspace."})
    priv_records.append(make_record(
        "P-10", "privacy", "At-rest data inventory", status="pass", llm_mode="none",
        expected="Complete list of patient-derived stores", observed={"files": len(inventory), "encrypted": 0},
        evidence=["10_privacy/at_rest_inventory.json"], design_ref="Protocol §15 P-10",
        notes="Unencrypted synthetic artifacts are documented, not gated.",
    ))

    for test_id, reason in {
        "P-01": "No network namespace/offline VM available in sandbox.",
        "P-02": "Packet capture not available; prior implementation-level offline check exists in tests/offline_verification_2026-12-16.json.",
        "P-03": "Browser network log/CSP check not measured; build has no external asset URLs (see frontend evidence).",
        "P-06": "Host-header rebinding check not measured.",
        "P-11": "XSS rendering not measured (no browser instrumentation).",
        "P-12": "Dependency licenses not measured.",
        "P-13": "No authentication surface; loopback-only documented in bind check.",
    }.items():
        priv_records.append(make_record(test_id, "privacy", f"Not measured: {test_id}", status="skip", llm_mode="none", expected="Protocol check executed", observed=reason, evidence=[], design_ref=f"Protocol §15 {test_id}", notes=reason))

    # Frontend smoke.
    try:
        with urllib.request.urlopen("http://127.0.0.1:3000", timeout=20) as response:
            html = response.read().decode("utf-8", errors="replace")
            status = response.status
    except Exception as exc:
        html = ""
        status = 0
        front_records.append(make_record("FE-HTTP", "frontend", "Frontend HTTP fetch error", status="error", llm_mode="none", expected="HTTP 200", observed=str(exc), evidence=[], design_ref="Protocol §16 smoke"))
    markers = {
        "stage": "MedNav / EHR Navigator" in html,
        "ask_input": "Ask a question" in html or "Ask" in html,
        "brand_clinician": "/brand/clinician.avif" in html,
        "brand_medgemma": "/brand/medgemma.avif" in html,
        "external_font": "fonts.googleapis" in html,
        "supabase": "supabase" in html.lower(),
    }
    write_json(FRONT / "ssr_check.json", {"status": status, "html_bytes": len(html), "markers": markers})
    front_records.append(make_record(
        "F-E-01", "frontend", "Stage UI SSR smoke", status="pass" if status == 200 and markers["stage"] and not markers["external_font"] and not markers["supabase"] else "fail",
        llm_mode="none", expected="Stage markers present; no external font/Supabase references",
        observed={"status": status, "markers": markers}, evidence=["11_frontend/ssr_check.json"], design_ref="Protocol §16 F-E-01",
        notes="HTTP/SSR smoke only; browser E2E not measured.",
    ))

    source_answer = (ROOT / "frontend" / "src" / "components" / "AnswerCard.tsx").read_text(encoding="utf-8")
    def stream_answer(name: str) -> str:
        path = BUNDLE / name
        if not path.exists():
            return ""
        payload = json.loads(path.read_text(encoding="utf-8"))
        return str(((payload.get("result") or {}).get("final_answer")) or "")

    terminals = {
        "no_data": "no_data" in source_answer and "No matching records found" in stream_answer("05_integration/I-07_no_facts.stream.json"),
        "clarify": "pending" in source_answer and "too broad" in stream_answer("05_integration/I-11b_scope_clarify.stream.json"),
        "synthesis_failed": "synthesis_failed" in source_answer and "Synthesis unavailable" in stream_answer("05_integration/I-08_synthesis_error.stream.json"),
        "source_unavailable": "source_unavailable" in source_answer and "FHIR server could not be reached" in stream_answer("09_robustness/cases/hapi_down.json"),
    }
    write_json(FRONT / "state_copy_check.json", terminals)
    front_records.append(make_record(
        "F-U-04", "frontend", "Terminal state copy present in UI source", status="pass" if all(terminals.values()) else "fail",
        llm_mode="none", expected="Distinct copy for all terminal states", observed=terminals,
        evidence=["11_frontend/state_copy_check.json"], design_ref="Protocol §16 F-U-04",
        notes="Source inspection, not rendered component test.",
    ))

    front_records.append(make_record(
        "F-E-07", "frontend", "Export samples available", status="pass" if (BUNDLE / "06_dataflow" / "export_sample.md").exists() and (BUNDLE / "06_dataflow" / "export_sample.json").exists() else "fail",
        llm_mode="fake", expected="Markdown/JSON export samples", observed="Reconstructed samples from captured fake-LLM run",
        evidence=["06_dataflow/export_sample.md", "06_dataflow/export_sample.json"], design_ref="Protocol §16 F-E-07",
        notes="UI download action not exercised.",
    ))

    for test_id, reason in {
        "F-U-01": "Vitest/Testing Library not configured.",
        "F-U-02": "Vitest not configured; free-text input exists in source.",
        "F-U-03": "Vitest not configured.",
        "F-U-05": "Standalone SourcesPanel component absent (see D-11).",
        "F-U-06": "Vitest not configured.",
        "F-U-07": "Vitest not configured; SettingsModal source inspected in Phase 0.",
        "F-U-08": "XSS rendering not measured.",
        "F-U-09": "Store/reducer tests not configured.",
        "F-U-10": "SSE client parser unit tests not configured.",
        "F-E-02": "Mode switch E2E not measured.",
        "F-E-03": "Settings endpoint change E2E not measured.",
        "F-E-04": "Terminal-state rendered E2E not measured; source copy checked.",
        "F-E-05": "Cancel E2E not measured.",
        "F-E-06": "Patient-switch E2E not measured.",
        "F-E-08": "Reload behavior not measured.",
        "F-E-09": "Backend-unreachable UI state not measured.",
        "F-E-10": "Offline UI behavior not measured.",
        "F-A-01": "Animation instrumentation absent; see D-16.",
        "F-A-02": "Animation direction audit not measured.",
        "F-A-03": "Idle animation audit not measured.",
        "F-A-04": "Reduced-motion check not measured.",
        "F-A-05": "Animation latency not measured.",
        "F-A-06": "Event-burst test not measured.",
        "F-A-07": "Screen-reader label check not measured.",
        "F-X-01": "axe-core not installed; accessibility audit not measured.",
        "F-X-02": "Keyboard-only E2E not measured.",
        "F-X-03": "Contrast audit not measured.",
        "F-X-04": "Zoom/text-spacing check not measured.",
        "F-X-05": "Accessibility tree snapshot not measured.",
    }.items():
        front_records.append(make_record(test_id, "frontend", f"Not measured: {test_id}", status="skip", llm_mode="none", expected="Protocol check executed", observed=reason, evidence=[], design_ref=f"Protocol §16 {test_id}", notes=reason))

    write_jsonl(PRIV / "results.jsonl", priv_records)
    write_jsonl(FRONT / "results.jsonl", front_records)
    print(json.dumps({
        "privacy": {s: sum(1 for r in priv_records if r["status"] == s) for s in ("pass", "fail", "skip", "error")},
        "frontend": {s: sum(1 for r in front_records if r["status"] == s) for s in ("pass", "fail", "skip", "error")},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
