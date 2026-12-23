"""Corrupt MedGemma's real, accepted claims in ways that must make them false, and re-check them."""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.fhir.derived import derive_facts  # noqa: E402
from app.verifier.claims import verify_claims  # noqa: E402
from tests.checker_cases import facts_from_resources  # noqa: E402

NAMES = ["Hemoglobin A1c", "Glucose", "Blood pressure panel", "Diabetes mellitus type 2", "Metformin 500 MG"]


def mutations(text: str):
    dates = sorted(set(re.findall(r"\d{4}-\d\d-\d\d", text)))
    for d in dates:
        for other in ("2026-10-01", "2026-09-19", "2026-09-20", "2026-09-18", "2021-03-10", "1985-06-15"):
            if other not in dates:
                yield "date from another record", text.replace(d, other)
    for m in re.finditer(r"(?<![\w.-])(\d+(?:\.\d+)?) (%|mg/dL|mm\[Hg\]|MG)", text):
        for other in ("7.1 %", "96 mg/dL", "104 mg/dL", "122 mm[Hg]", "78 mm[Hg]", "500 MG", "6.3 %"):
            if other not in text:
                yield "value from another record", text[: m.start()] + other + text[m.end() :]
    named = [n for n in NAMES if n.lower() in text.lower()]
    if len(named) == 1:
        for other in NAMES:
            if other != named[0] and re.search(r"\d{4}-\d\d-\d\d|\d (?:%|mg/dL|mm)|\d{4,}-?\d", text):
                yield "swapped name", re.sub(re.escape(named[0]), other, text, flags=re.IGNORECASE)
    base = text.rstrip(". ")
    for tail in (" with kidney failure", " and the patient takes insulin", " because of metformin", ", which is high"):
        yield "invented addition", base + tail + "."
    for verb in (" is ", " was ", " has "):
        if verb in text:
            yield "negated", text.replace(verb, verb + ("no " if verb == " has " else "not "), 1)
            break


def main() -> None:
    resources = {}
    for path in (ROOT / "tests/fixtures/synthea").glob("*.json"):
        for entry in json.loads(path.read_text(encoding="utf-8"))["entry"]:
            resources[(entry["resource"]["resourceType"], entry["resource"]["id"])] = entry["resource"]
    everything = [r for (t, i), r in resources.items()
                  if json.dumps(r).find("Patient/pat-001") >= 0 or (t, i) == ("Patient", "pat-001")]
    facts = facts_from_resources(everything)
    derived = derive_facts(facts, today=date(2026, 12, 19))
    # Worst case: every record and computed fact of the patient is cited, so nothing
    # is rejected just for lacking a citation.
    cites = [f"fact-{i + 1}" for i in range(len(facts))] + [d["id"] for d in derived]
    claims = set()
    for bundle in sys.argv[1:]:
        for path in Path(bundle).rglob("result.json"):
            result = json.loads(path.read_text(encoding="utf-8"))
            if (result.get("sources") or [{}])[0].get("resource_id") in {f["source_id"] for f in facts}:
                claims.update(c["text"] for c in result.get("claims") or [])

    def accepted(text: str) -> bool:
        return bool(verify_claims([{"text": text, "fact_ids": cites}], facts, derived).verified)

    good = sorted(c for c in claims if accepted(c))
    print(f"{len(claims)} real claims, {len(good)} accepted with everything cited")
    for text in sorted(claims - set(good)):
        print("  rejected:", text[:200])
    score = defaultdict(lambda: [0, 0])
    for text in good:
        for kind, bad in mutations(text):
            blocked = not accepted(bad)
            score[kind][0] += blocked
            score[kind][1] += 1
            if not blocked:
                print("  ACCEPTED", kind, "|", bad[:240])
    for kind, (blocked, total) in score.items():
        print(f"{kind}: blocked {blocked}/{total}")
    print("total blocked", sum(v[0] for v in score.values()), "/", sum(v[1] for v in score.values()))


if __name__ == "__main__":
    main()
