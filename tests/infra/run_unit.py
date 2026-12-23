"""Run the backend unit suite and convert JUnit XML to universal result records."""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from result_records import BUNDLE, ROOT, make_record, redact, utc_now, write_json, write_jsonl  # noqa: E402

OUT = BUNDLE / "03_unit"
PY = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"


def parse_junit(path: Path) -> tuple[dict[str, int], list[dict[str, Any]]]:
    tree = ET.parse(path)
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    counts = {
        "tests": sum(int(s.get("tests", 0)) for s in suites),
        "failures": sum(int(s.get("failures", 0)) for s in suites),
        "errors": sum(int(s.get("errors", 0)) for s in suites),
        "skipped": sum(int(s.get("skipped", 0)) for s in suites),
    }
    records: list[dict[str, Any]] = []
    index = 0
    for suite in suites:
        for case in suite.iter("testcase"):
            index += 1
            failure = case.find("failure")
            error = case.find("error")
            skipped = case.find("skipped")
            if failure is not None:
                status = "fail"
                observed = (failure.get("message") or failure.text or "assertion failed")[:1000]
            elif error is not None:
                status = "error"
                observed = (error.get("message") or error.text or "test error")[:1000]
            elif skipped is not None:
                status = "skip"
                observed = (skipped.get("message") or skipped.text or "skipped")[:300]
            else:
                status = "pass"
                observed = "pytest testcase passed"
            records.append(make_record(
                f"U-EXIST-{index:03d}",
                "unit",
                f"{case.get('classname', '')}.{case.get('name', '')}",
                status=status,
                llm_mode="none",
                expected="backend pytest testcase passes",
                observed=observed,
                evidence=["03_unit/junit.xml"],
                design_ref=f"pytest nodeid: {case.get('classname', '')}::{case.get('name', '')}",
                notes=f"time={case.get('time', 'not_measured')}",
                started_at=datetime.now(timezone.utc).isoformat(),
                duration_ms=int(float(case.get("time", "0") or 0) * 1000),
            ))
    return counts, records


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    junit = OUT / "junit.xml"
    command = [str(PY), "-m", "pytest", "-q", f"--junitxml={junit}"]
    started = utc_now()
    completed = subprocess.run(command, cwd=str(ROOT / "backend"), capture_output=True, text=True, timeout=600, check=False)
    (OUT / "pytest_stdout.txt").write_text(redact(completed.stdout), encoding="utf-8")
    (OUT / "pytest_stderr.txt").write_text(redact(completed.stderr), encoding="utf-8")

    counts, records = parse_junit(junit)
    write_jsonl(OUT / "results.jsonl", records)
    coverage = {
        "status": "not_measured",
        "reason": "pytest-cov/coverage modules were not installed; pip install failed because the volume had no free space.",
        "attempted_command": f"{PY} -m pytest --cov=app --cov-branch",
        "junit_counts": counts,
    }
    write_json(OUT / "coverage.json", coverage)

    summary = make_record(
        "U-EXIST-SUMMARY",
        "unit",
        "Existing backend pytest suite",
        status="pass" if counts["failures"] == 0 and counts["errors"] == 0 and completed.returncode == 0 else "fail",
        llm_mode="none",
        expected="0 failures, 0 errors",
        observed=counts,
        evidence=["03_unit/junit.xml", "03_unit/pytest_stdout.txt", "03_unit/results.jsonl"],
        design_ref="Protocol §8 (existing suite evidence)",
        notes=f"pytest returncode={completed.returncode}; coverage not_measured",
        started_at=started,
        duration_ms=0,
    )
    write_jsonl(OUT / "results.jsonl", [summary], append=True)

    print(json.dumps({"counts": counts, "pytest_returncode": completed.returncode, "records": len(records) + 1}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
