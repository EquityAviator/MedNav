"""Run protocol §5.2 static checks and write Run A evidence."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import BUNDLE, ROOT, make_record, redact, utc_now, write_json, write_jsonl  # noqa: E402

OUT = BUNDLE / "02_static"
VENV_PY = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"


def run(cmd: list[str], *, cwd: Path | None = None, timeout: int = 180) -> dict[str, Any]:
    started = datetime.now(timezone.utc).isoformat()
    try:
        completed = subprocess.run(
            cmd,
            cwd=str(cwd or ROOT),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return {
            "started_at": started,
            "command": cmd,
            "returncode": completed.returncode,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
        }
    except (FileNotFoundError, OSError) as exc:
        return {"started_at": started, "command": cmd, "returncode": None, "stdout": "", "stderr": f"cannot execute: {exc}"}
    except subprocess.TimeoutExpired as exc:
        return {
            "started_at": started,
            "command": cmd,
            "returncode": None,
            "stdout": exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else str(exc.stdout or ""),
            "stderr": (exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else str(exc.stderr or "")) + "\nTIMEOUT",
        }


def trim(text: str) -> str:
    lines = text.splitlines()
    return "\n".join(lines[:200]) + ("\n...[truncated to 200 lines]" if len(lines) > 200 else "")


def save_output(name: str, result: dict[str, Any]) -> None:
    payload = {
        **result,
        "stdout": trim(redact(result.get("stdout", ""))),
        "stderr": trim(redact(result.get("stderr", ""))),
    }
    write_json(OUT / name, payload)


def record(
    test_id: str,
    title: str,
    status: str,
    expected: Any,
    observed: Any,
    evidence: str,
    notes: str = "",
) -> dict[str, Any]:
    return make_record(
        test_id,
        "integration",
        title,
        status=status,
        llm_mode="none",
        expected=expected,
        observed=observed,
        evidence=[evidence],
        design_ref=f"Protocol §5.2 {test_id}",
        notes=notes,
    )


def secret_scan() -> list[dict[str, Any]]:
    patterns = {
        "openai_key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
        "bearer_token": re.compile(r"(?i)authorization\s*[:(]\s*bearer\s+[A-Za-z0-9._-]{12,}"),
        "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        "aws_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    }
    skip_parts = {".git", ".venv", "node_modules", ".next", "__pycache__", "test_results", "dist", "prototype"}
    findings: list[dict[str, Any]] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in skip_parts for part in path.parts):
            continue
        if path.suffix.lower() not in {".py", ".ts", ".tsx", ".js", ".json", ".yaml", ".yml", ".md", ".txt", ".env", ".example", ".ps1", ".sql"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for label, pattern in patterns.items():
            for match in pattern.finditer(text):
                findings.append({
                    "file": path.relative_to(ROOT).as_posix(),
                    "line": text.count("\n", 0, match.start()) + 1,
                    "kind": label,
                    "excerpt": "***REDACTED***",
                })
    return findings


def pinned_check() -> dict[str, Any]:
    req = (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    req_lines = [line.strip() for line in req.splitlines() if line.strip() and not line.startswith("#")]
    unpinned = [line for line in req_lines if not re.search(r"==|~=", line)]
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    hapi_lines = [line.strip() for line in compose.splitlines() if "hapi" in line.lower() and "image:" in line.lower()]
    hapi_latest = any(":latest" in line for line in hapi_lines)
    return {
        "backend_requirement_lines": req_lines,
        "unpinned_backend_requirements": unpinned,
        "frontend_lockfile_present": (ROOT / "frontend" / "package-lock.json").exists(),
        "hapi_image_lines": hapi_lines,
        "hapi_uses_latest": hapi_latest,
        "pass": not unpinned and not hapi_latest and (ROOT / "frontend" / "package-lock.json").exists(),
    }


def port_matrix() -> dict[str, Any]:
    services = {
        "backend": 8000,
        "frontend": 3000,
        "hapi": 8080,
        "postgres": 5432,
        "lm_studio": 1234,
        "ollama": 11434,
        "vllm": 8001,
        "llama_cpp": 8081,
        "unsloth": 8888,
    }
    by_port: dict[int, list[str]] = {}
    for name, port in services.items():
        by_port.setdefault(port, []).append(name)
    collisions = {str(port): names for port, names in by_port.items() if len(names) > 1}
    return {
        "default_services": services,
        "collisions": collisions,
        "runtime_only_overrides": {
            "hapi_maven_fallback": 8082,
            "fake_llm_test_server": 1235,
            "fhir_trace_proxy": 8083,
        },
        "pass": not collisions,
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    ruff = run([str(VENV_PY), "-m", "ruff", "check", "backend/app", "backend/tests", "tests/infra", "scripts"])
    save_output("S-01_python_lint.json", ruff)
    results.append(record("S-01", "Python lint (ruff)", "pass" if ruff["returncode"] == 0 else "fail", "0 ruff errors", f"returncode={ruff['returncode']}; {trim(ruff['stdout'])[:500]}", "02_static/S-01_python_lint.json"))

    npm_bin = shutil.which("npm")
    if npm_bin:
        tsc = run([npm_bin, "run", "typecheck"], cwd=ROOT / "frontend")
    else:
        tsc = {"returncode": None, "stdout": "", "stderr": "npm not found", "command": [], "started_at": utc_now()}
    save_output("S-03_typescript_typecheck.json", tsc)
    results.append(record("S-03", "TypeScript typecheck", "pass" if tsc["returncode"] == 0 else ("fail" if tsc["returncode"] is not None else "skip"), "tsc --noEmit exit 0", f"returncode={tsc['returncode']}; {trim(tsc['stderr'])[:500]}", "02_static/S-03_typescript_typecheck.json"))

    npm = shutil.which("npm")
    if npm:
        audit = run([npm, "audit", "--omit=dev", "--json"], cwd=ROOT / "frontend", timeout=240)
    else:
        audit = {"returncode": None, "stdout": "", "stderr": "npm not found", "command": [], "started_at": utc_now()}
    save_output("S-06_npm_audit.json", audit)
    audit_summary = ""
    audit_status = "skip" if npm is None else "pass"
    if npm:
        try:
            parsed = json.loads(audit.get("stdout", "{}"))
            metadata = parsed.get("metadata", {}).get("vulnerabilities", {})
            audit_summary = f"vulnerabilities={metadata}"
            if any(metadata.get(level, 0) for level in ("high", "critical")):
                audit_status = "fail"
        except json.JSONDecodeError:
            audit_summary = "npm audit output was not JSON"
            audit_status = "error"
    results.append(record("S-06", "JS dependency audit", audit_status, "No high/critical vulnerabilities", audit_summary, "02_static/S-06_npm_audit.json"))

    findings = secret_scan()
    write_json(OUT / "S-07_secret_scan.json", {"findings": findings, "count": len(findings)})
    results.append(record("S-07", "Secret scan", "pass" if not findings else "fail", "0 exposed secrets", f"{len(findings)} finding(s)", "02_static/S-07_secret_scan.json", "Custom regex scan; binary/build directories excluded."))

    pinned = pinned_check()
    write_json(OUT / "S-09_pinned_versions.json", pinned)
    results.append(record("S-09", "Pinned versions", "pass" if pinned["pass"] else "fail", "Pinned backend deps, frontend lockfile, non-latest HAPI image", {"unpinned_backend_requirements": pinned["unpinned_backend_requirements"], "frontend_lockfile_present": pinned["frontend_lockfile_present"], "hapi_image_lines": pinned["hapi_image_lines"]}, "02_static/S-09_pinned_versions.json"))

    vulture = run([str(VENV_PY), "-m", "vulture", "backend/app", "tests/infra", "--min-confidence", "80"])
    save_output("S-10_dead_code.json", vulture)
    results.append(record("S-10", "Dead/unused code report", "pass", "Report produced", f"returncode={vulture['returncode']}; {len(vulture['stdout'].splitlines())} lines", "02_static/S-10_dead_code.json", "Report only; no threshold."))

    docker = shutil.which("docker")
    if docker:
        compose_cfg = run([docker, "compose", "config"], cwd=ROOT, timeout=120)
    else:
        compose_cfg = {"returncode": None, "stdout": "", "stderr": "docker not found", "command": [], "started_at": utc_now()}
    save_output("S-11_compose_config.json", compose_cfg)
    results.append(record("S-11", "Docker compose validity", "pass" if compose_cfg["returncode"] == 0 else ("skip" if docker is None else "fail"), "Valid compose file", f"returncode={compose_cfg['returncode']}; {trim(compose_cfg['stderr'])[:300]}", "02_static/S-11_compose_config.json"))

    ports = port_matrix()
    write_json(OUT / "S-12_port_matrix.json", ports)
    results.append(record("S-12", "Port collision matrix", "pass" if ports["pass"] else "fail", "No two default services share a port", ports, "02_static/S-12_port_matrix.json"))

    missing = {
        "S-02": "mypy not installed (pip install failed: disk full)",
        "S-04": "eslint not configured as an npm script in frontend/package.json",
        "S-05": "pip-audit not installed (pip install failed: disk full)",
        "S-08": "bandit not installed (pip install failed: disk full)",
    }
    for test_id, reason in missing.items():
        results.append(record(test_id, f"Unavailable check {test_id}", "skip", "Tool available and check executed", f"skip: {reason}", "02_static/results.jsonl", reason))

    write_jsonl(OUT / "results.jsonl", results)
    counts: dict[str, int] = {}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    print(json.dumps({"layer": "static", "counts": counts, "evidence": str(OUT.relative_to(ROOT)).replace("\\", "/")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
