"""Turn Synthea bundles into compact MedNav fixtures and load them into local HAPI.

python tests/infra/import_synthea.py convert <synthea fhir dir>   -> tests/fixtures_rich/syn-NN.json.gz
python tests/infra/import_synthea.py load [--base-url URL]

Patients get ids syn-01.. so the existing pat-00x fixtures are untouched. Links to
practitioners, payers and encounters are dropped: MedNav does not read them.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "tests" / "fixtures_rich"
KEEP = {
    "Patient": ("name", "gender", "birthDate"),
    "Observation": ("status", "category", "code", "effectiveDateTime", "valueQuantity", "valueCodeableConcept",
                    "valueString", "component"),
    "Condition": ("clinicalStatus", "verificationStatus", "category", "code", "onsetDateTime", "abatementDateTime",
                  "recordedDate"),
    "MedicationRequest": ("status", "intent", "medicationCodeableConcept", "authoredOn", "dosageInstruction"),
    "AllergyIntolerance": ("clinicalStatus", "verificationStatus", "type", "category", "criticality", "code",
                           "recordedDate", "reaction"),
    "Immunization": ("status", "vaccineCode", "occurrenceDateTime"),
    "Encounter": ("status", "class", "type", "period", "reasonCode"),
    "Procedure": ("status", "code", "performedDateTime", "performedPeriod"),
}
SUBJECT = {"AllergyIntolerance": "patient", "Immunization": "patient"}


def convert(source: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    number = 0
    for path in sorted(source.glob("*.json")):
        resources = [e["resource"] for e in json.loads(path.read_text(encoding="utf-8")).get("entry", [])]
        patient = next((r for r in resources if r["resourceType"] == "Patient"), None)
        if patient is None or patient.get("deceasedDateTime"):
            continue
        number += 1
        pid = f"syn-{number:02d}"
        counters: dict[str, int] = {}
        out: list[dict[str, Any]] = []
        for r in resources:
            kind = r["resourceType"]
            if kind not in KEEP:
                continue
            item = {"resourceType": kind, **{k: r[k] for k in KEEP[kind] if k in r}}
            if kind == "Patient":
                item["id"] = pid
                name = next(n for n in r["name"] if n.get("use") != "maiden")
                clean = [re.sub(r"\d", "", g) for g in name["given"][:1]]
                item["name"] = [{"given": clean, "family": re.sub(r"\d", "", name["family"])}]
            else:
                counters[kind] = counters.get(kind, 0) + 1
                item["id"] = f"{pid}-{kind.lower()[:4]}-{counters[kind]:04d}"
                item[SUBJECT.get(kind, "subject")] = {"reference": f"Patient/{pid}"}
            out.append(item)
        with gzip.GzipFile(OUT / f"{pid}.json.gz", "wb", mtime=0) as handle:
            handle.write(json.dumps(out, separators=(",", ":"), ensure_ascii=False).encode())
        print(pid, len(out), counters)


def read_rich() -> dict[str, list[dict[str, Any]]]:
    return {p.name.split(".")[0]: json.loads(gzip.decompress(p.read_bytes())) for p in sorted(OUT.glob("*.json.gz"))}


def load(base_url: str) -> None:
    def post(resources: list[dict[str, Any]]) -> int:
        body = {"resourceType": "Bundle", "type": "transaction", "entry": [
            {"resource": r, "request": {"method": "PUT", "url": f"{r['resourceType']}/{r['id']}"}} for r in resources]}
        req = urllib.request.Request(base_url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/fhir+json"})
        with urllib.request.urlopen(req, timeout=120) as response:
            return len(json.load(response)["entry"])

    def one(resources: list[dict[str, Any]]) -> int:
        return sum(post(resources[i : i + 200]) for i in range(0, len(resources), 200))

    patients = read_rich()
    with ThreadPoolExecutor(3) as pool:
        done = sum(pool.map(one, patients.values()))
    expected = sum(map(len, patients.values()))
    print(f"loaded {done}/{expected} resources for {len(patients)} patients")
    if done != expected:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["convert", "load"])
    parser.add_argument("source", nargs="?")
    parser.add_argument("--base-url", default="http://127.0.0.1:8082/fhir")
    args = parser.parse_args()
    convert(Path(args.source)) if args.action == "convert" else load(args.base_url)


if __name__ == "__main__":
    main()
