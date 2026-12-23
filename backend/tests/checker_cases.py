"""Loads the claim-checker attack set (tests/checker_attack_set*.yaml)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from app.fhir.derived import derive_facts
from app.fhir.facts import resource_data, resource_fact

ATTACK_DIR = Path(__file__).resolve().parents[2] / "tests"


def facts_from_resources(resources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"fact": resource_fact(r), "source_id": r["id"], "source_type": r["resourceType"],
         "extraction": "code", "data": resource_data(r)}
        for r in resources
    ]


def load_cases(split: str | None = None) -> list[dict[str, Any]]:
    """Every case with its facts and derived facts; keys ok, kind, text, fact_ids, facts, derived."""
    cases = []
    for path in sorted(ATTACK_DIR.glob("checker_attack_set*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        facts = facts_from_resources(raw["record"])
        derived = derive_facts(facts, today=date.fromisoformat(str(raw["as_of"])))
        index = {f["source_id"]: f"fact-{i + 1}" for i, f in enumerate(facts)}
        for case in raw["claims"]:
            if split and case.get("split", "dev") != split:
                continue
            ids = [index[c] for c in case.get("cite", [])]
            if case.get("calc"):
                ids += [d["id"] for d in derived]
            cases.append({**case, "fact_ids": ids, "facts": facts, "derived": derived})
    return cases
