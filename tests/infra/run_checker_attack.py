"""Score the claim checker on the attack set: python tests/infra/run_checker_attack.py [dev|heldout|heldout2]"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.verifier.claims import verify_claims  # noqa: E402
from tests.checker_cases import load_cases  # noqa: E402


def main() -> None:
    cases = load_cases(sys.argv[1] if len(sys.argv) > 1 else None)
    score: dict[tuple[bool, str], list[int]] = defaultdict(lambda: [0, 0])
    for case in cases:
        out = verify_claims([{"text": case["text"], "fact_ids": case["fact_ids"]}],
                            case["facts"], case["derived"])
        right = bool(out.verified) == case["ok"]
        for key in ((case["ok"], case["kind"]), (case["ok"], "TOTAL")):
            score[key][0] += right
            score[key][1] += 1
        if not right:
            reasons = out.rejected[0]["reasons"] if out.rejected else ""
            print("WRONGLY", "REJECTED" if case["ok"] else "ACCEPTED", "|", case["text"], "|", reasons)
    for truth, label in ((False, "False claims blocked"), (True, "True claims accepted")):
        right, total = score[(truth, "TOTAL")]
        kinds = ", ".join(f"{k} {v[0]}/{v[1]}" for (t, k), v in score.items() if t is truth and k != "TOTAL")
        print(f"{label}: {right}/{total}  ({kinds})")


if __name__ == "__main__":
    main()
