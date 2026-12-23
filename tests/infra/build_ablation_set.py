"""Build tests/ablation_set.json: questions + answers computed from the raw records.

The answer key imports nothing from the app, so an app bug cannot also be in the key.
Questions with no single clear answer (two different results on the deciding date,
a change under 5 %) are left out rather than graded generously.

Usage: python tests/infra/build_ablation_set.py
"""

from __future__ import annotations

import json
import random
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from import_synthea import read_rich

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "tests" / "ablation_set.json"
AS_OF = date(2026, 12, 19)
PILOT = {"syn-01", "syn-02", "syn-03"}  # used to debug the runner and grader; scored apart

# code -> (plain question name, lay question about the latest value)
LABS = {
    "4548-4": ("HbA1c", "What is the patient's three-month average sugar test showing now?"),
    "18262-6": ("LDL cholesterol", "What is the patient's bad cholesterol at the moment?"),
    "38483-4": ("creatinine", None),
    "33914-3": ("eGFR", "How well are the patient's kidneys filtering, according to the newest test?"),
    "777-3": ("platelet count", "What did the last test of the patient's clotting cells show?"),
    "29463-7": ("body weight", "How heavy is the patient now?"),
}
DRUGS = [  # lay question, drug-name fragments that make it true
    ("Is the patient on a water pill right now?", ["hydrochlorothiazide"]),
    ("Is the patient currently taking anything to lower cholesterol?", ["simvastatin", "atorvastatin"]),
    ("Does the patient take any medicine for diabetes at present?", ["metformin", "insulin"]),
    ("Is the patient using an inhaler at the moment?", ["albuterol"]),
    ("Is the patient currently on medicine for high blood pressure?",
     ["lisinopril", "amlodipine", "hydrochlorothiazide", "metoprolol"]),
]
DRUG_EXACT = ["lisinopril", "simvastatin", "metformin", "amlodipine", "hydrochlorothiazide"]
CONDITIONS = [  # lay question, name fragment, words that also show the right record was found
    ("Has the patient been diagnosed with high blood pressure?", "essential hypertension"),
    ("Does the patient have a diagnosis of thinning bones?", "osteoporosis"),
    ("Does the patient have an underactive thyroid?", "hypothyroidism"),
    ("Has the patient been diagnosed with asthma?", "asthma"),
    ("Is there a diagnosis of low red blood cells?", "anemia"),
    ("Does the patient have heart disease?", "ischemic heart disease"),
    ("Does the patient stop breathing during sleep, according to the diagnoses?", "sleep apnea"),
]
ONSET = [("high blood pressure", "essential hypertension"), ("anemia", "anemia"), ("prediabetes", "prediabetes"),
         ("obesity", "body mass index 30+"), ("heart disease", "ischemic heart disease"), ("asthma", "asthma")]


def day(value: Any) -> str:
    return str(value or "")[:10]


def years(born: str, on: str) -> int:
    b, o = date.fromisoformat(born), date.fromisoformat(on)
    return o.year - b.year - ((o.month, o.day) < (b.month, b.day))


class Patient:
    def __init__(self, pid: str, resources: list[dict[str, Any]]) -> None:
        self.id = pid
        self.by: dict[str, list[dict[str, Any]]] = {}
        for r in resources:
            self.by.setdefault(r["resourceType"], []).append(r)
        self.born = self.by["Patient"][0]["birthDate"]

    def series(self, code: str) -> list[tuple[str, float]]:
        rows = [(day(o["effectiveDateTime"]), float(o["valueQuantity"]["value"])) for o in self.by.get("Observation", [])
                if "valueQuantity" in o and code in [c["code"] for c in o["code"]["coding"]]]
        return sorted(rows)

    def conditions(self, fragment: str) -> list[dict[str, Any]]:
        return [c for c in self.by.get("Condition", []) if fragment in c["code"]["text"].lower()]

    def drugs(self, fragments: list[str], status: str) -> list[str]:
        return sorted({f for f in fragments for m in self.by.get("MedicationRequest", [])
                       if m["status"] == status and f in m["medicationCodeableConcept"]["text"].lower()})


def one_value(rows: list[tuple[str, float]], on: str) -> float | None:
    values = {v for d, v in rows if d == on}
    return values.pop() if len(values) == 1 else None


def questions(p: Patient) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(category: str, question: str, kind: str, **truth: Any) -> None:
        out.append({"patient_id": p.id, "category": category, "question": question, "kind": kind, "truth": truth})

    for code, (name, lay) in LABS.items():
        rows = p.series(code)
        if not rows:
            if code == "4548-4":
                add("absence", "What is the patient's latest HbA1c?", "absent")
            continue
        first, last = rows[0][0], rows[-1][0]
        v0, v1 = one_value(rows, first), one_value(rows, last)
        if v1 is not None:
            add("latest value", f"What is the patient's latest {name}?", "value", values=[v1])
            add("latest date", f"When was the patient's {name} last measured?", "date", date=last)
            if lay:
                add("plain language: result", lay, "value", values=[v1])
        if len(rows) >= 4 and v0 and v1 is not None and abs(v1 - v0) / abs(v0) >= 0.05:
            way = "up" if v1 > v0 else "down"
            add("change over time", f"Has the patient's {name} gone up or down since the first result on record?",
                "direction", way=way)
            top = max(v for _, v in rows)
            when = {d for d, v in rows if v == top}
            if len(when) == 1:
                add("highest ever", f"What is the highest {name} ever recorded for this patient?", "value", values=[top])
        if len(rows) >= 4:
            add("count", f"How many {name} results does the patient have on record?", "number", number=len(rows))

    bp = sorted((o for o in p.by.get("Observation", []) if "component" in o
                 and o["code"]["coding"][0]["code"] == "85354-9"), key=lambda o: o["effectiveDateTime"])
    if bp and [day(o["effectiveDateTime"]) for o in bp].count(day(bp[-1]["effectiveDateTime"])) == 1:
        parts = [float(c["valueQuantity"]["value"]) for c in bp[-1]["component"]]
        add("latest value", "What was the most recent blood pressure?", "value", values=parts)

    a1c, ldl = p.series("4548-4"), p.series("18262-6")
    if a1c and ldl:
        pair = [one_value(a1c, a1c[-1][0]), one_value(ldl, ldl[-1][0])]
        if None not in pair:
            add("two results at once", "What are the latest HbA1c and the latest LDL cholesterol?", "value", values=pair)

    add("age", "How old is the patient?", "number", number=years(p.born, AS_OF.isoformat()))
    for name, fragment in ONSET:
        found = {day(c.get("onsetDateTime")) for c in p.conditions(fragment)} - {""}
        if len(found) == 1:
            onset = found.pop()
            add("diagnosis date", f"When did the patient's {name} start?", "date", date=onset)
            add("age at diagnosis", f"How old was the patient when {name} was first recorded?", "number",
                number=years(p.born, onset))

    for lay, fragments in DRUGS:
        active, past = p.drugs(fragments, "active"), p.drugs(fragments, "completed")
        add("plain language: medicine", lay, "yesno", yes=bool(active), names=active or fragments, past=past)
    for drug in DRUG_EXACT:
        active, past = p.drugs([drug], "active"), p.drugs([drug], "completed")
        if active or past:
            add("current medicine by name", f"Is the patient currently taking {drug}?", "yesno",
                yes=bool(active), names=[drug], past=past)

    for lay, fragment in CONDITIONS:
        found = p.conditions(fragment)
        add("plain language: condition", lay, "yesno", yes=bool(found), names=[fragment], past=[])

    allergies = [a["code"]["text"].rsplit(" (", 1)[0] for a in p.by.get("AllergyIntolerance", [])]
    named = [a for a in allergies if a != "Allergic disposition"]
    if named:
        add("allergies", "What is the patient allergic to?", "set", names=named)
        foods = [a for a in named if a in {"Eggs (edible)", "Eggs", "Cow's milk", "Tree nut", "Shellfish", "Fish"}]
        if foods:
            add("allergies", "Which foods must the patient avoid because of allergies?", "set", names=foods)
    else:
        add("absence", "What is the patient allergic to?", "absent")

    flu = [day(i["occurrenceDateTime"]) for i in p.by.get("Immunization", []) if "Influenza" in i["vaccineCode"]["text"]]
    if flu:
        add("vaccines", "When was the patient's last flu shot?", "date", date=max(flu))
    shingles = any("zoster" in i["vaccineCode"]["text"] for i in p.by.get("Immunization", []))
    add("vaccines", "Has the patient had a shingles shot?", "yesno", yes=shingles, names=["zoster"], past=[])
    add("visits", "When was the patient last seen?", "date", date=max(day(e["period"]["start"]) for e in p.by["Encounter"]))
    return out


# Questions kept per category (all patients together), so no category dominates.
KEEP = {"plain language: medicine": 24, "plain language: condition": 24, "plain language: result": 24}
DEFAULT_KEEP = 14


def main() -> None:
    rng = random.Random(20261219)
    pool = [q for pid, rs in read_rich().items() for q in questions(Patient(pid, rs))]
    chosen: list[dict[str, Any]] = []
    for category in sorted({q["category"] for q in pool}):
        group = [q for q in pool if q["category"] == category]
        rng.shuffle(group)
        limit = KEEP.get(category, DEFAULT_KEEP)
        yes = [q for q in group if q["truth"].get("yes") is True]
        no = [q for q in group if q["truth"].get("yes") is False]
        rest = [q for q in group if "yes" not in q["truth"]]
        # Balance yes and no; prefer "no" cases where the drug was taken in the past (the trap).
        no.sort(key=lambda q: not q["truth"]["past"])
        half = limit // 2
        take = yes[:half] + no[:half] + rest if yes or no else rest
        chosen += take[:limit]
    chosen.sort(key=lambda q: (q["patient_id"], q["category"], q["question"]))
    for i, q in enumerate(chosen, 1):
        q["id"] = f"a{i:03d}"
        q["split"] = "pilot" if q["patient_id"] in PILOT else "test"
    OUT.write_text(json.dumps({"as_of": AS_OF.isoformat(), "questions": chosen}, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    print(len(pool), "possible;", len(chosen), "chosen;", Counter(q["split"] for q in chosen),
          len({q["patient_id"] for q in chosen}), "patients")
    for category, n in sorted(Counter(q["category"] for q in chosen).items()):
        print(f"  {n:3d} {category}")


if __name__ == "__main__":
    main()
