"""Seed a local HAPI FHIR server with one synthetic patient bundle (dev helper).

Usage (from backend/):
    python ../scripts/seed_sample_patient.py [--fhir-base-url http://127.0.0.1:8082/fhir]

Synthetic data only (MedNav demo patient pat-001). Not for clinical use.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed MedNav sample patient into local HAPI FHIR")
    parser.add_argument("--fhir-base-url", default="http://127.0.0.1:8082/fhir")
    args = parser.parse_args()

    bundle_path = Path(__file__).resolve().parent / "sample_data" / "patient_pat_001_bundle.json"
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    url = args.fhir_base_url.rstrip("/")
    response = httpx.post(
        url,
        json=bundle,
        headers={"Content-Type": "application/fhir+json", "Accept": "application/fhir+json"},
        timeout=60,
    )
    print(f"POST {url} -> HTTP {response.status_code}")
    if response.status_code >= 400:
        print(response.text[:1000])
        return 1
    print(response.text[:500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
