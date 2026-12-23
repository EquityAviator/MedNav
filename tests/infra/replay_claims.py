"""Re-check MedGemma's saved claims with the current checker, offline.

python tests/infra/replay_claims.py <bundle dir> [...]
Facts are rebuilt from tests/fixtures and matched to each saved run by its sources.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.fhir.derived import derive_facts  # noqa: E402
from app.verifier.claims import verify_claims  # noqa: E402
from tests.checker_cases import facts_from_resources  # noqa: E402


def main() -> None:
    resources = {}
    for path in (ROOT / "tests/fixtures/synthea").glob("*.json"):
        for entry in json.loads(path.read_text(encoding="utf-8"))["entry"]:
            r = entry["resource"]
            resources[(r["resourceType"], r["id"])] = r
    seen: dict[str, tuple[bool, bool, str]] = {}
    runs = 0
    for bundle in sys.argv[1:]:
        for path in sorted(Path(bundle).rglob("*.json")):
            try:
                result = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if not isinstance(result, dict) or not isinstance(result.get("sources"), list):
                continue
            keys = [(s["resource_type"], s["resource_id"]) for s in result["sources"]]
            if not keys or any(k not in resources for k in keys):
                continue
            facts = facts_from_resources([resources[k] for k in keys])
            derived = derive_facts(facts, today=date(2026, 12, 19))
            runs += 1
            for before, claims in ((True, result.get("claims")), (False, result.get("rejected_claims"))):
                for claim in claims or []:
                    cites = [*(claim.get("fact_ids") or []), *(claim.get("derived_ids") or [])]
                    out = verify_claims([{"text": claim["text"], "fact_ids": cites}], facts, derived)
                    reasons = "; ".join(out.rejected[0]["reasons"]) if out.rejected else ""
                    seen[f"{claim['text']} {sorted(map(str, cites))}"] = (before, bool(out.verified), reasons)
    kept = [k for k, (b, a, _) in seen.items() if b and a]
    lost = [(k, r) for k, (b, a, r) in seen.items() if b and not a]
    gained = [k for k, (b, a, _) in seen.items() if a and not b]
    for text, reason in lost:
        print("NOW REJECTED |", text[:260], "|", reason[:300])
    for text in gained:
        print("NOW ACCEPTED |", text[:260])
    print(f"{runs} runs, {len(seen)} distinct claims: {len(kept)} still accepted, {len(lost)} newly rejected, "
          f"{len(gained)} newly accepted")


if __name__ == "__main__":
    main()
