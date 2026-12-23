"""Grade saved ablation answers against the independent key. No model, no app code.

Each answer gets one outcome:
  correct    gives the right answer directly
  incomplete the right record is there but inside a list of more than 3 items to read
             through, or only part of what was asked is given
  no_answer  asks to rephrase, says it could not answer, or (code only) shows other records.
             Code only quotes records, so an off-topic quote is unhelpful but not false
  wrong      states something the record contradicts, answers with a different item, or says
             "none found" when there is one

Usage: python tests/infra/grade_ablation.py <run dir> [--split test] [--show model:wrong]
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from math import comb
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MODES = ("code", "model", "hybrid")
MAX_ITEMS = 3
MONTHS = "january february march april may june july august september october november december".split()
UP = r"\b(?:up|increas\w*|risen|rose|higher|gained)\b"
DOWN = r"\b(?:down|decreas\w*|fallen|fell|lower|dropped|declin\w*|lost)\b"
NEGATIVE = r"\b(?:no|not|n't|never|none|without|neither|does not|is not)\b"
ALIASES = {"essential hypertension": ["hypertension", "high blood pressure"], "ischemic heart disease": ["heart disease"],
           "zoster": ["zoster", "shingles"], "hydrochlorothiazide": ["hydrochlorothiazide"],
           "Eggs (edible)": ["egg"], "Tree nut": ["tree nut"], "Penicillin V": ["penicillin"]}


def text_of(row: dict[str, Any]) -> str:
    """What the answer claims, without record ids, codes and the "showing N of M" notes."""
    text = " ".join(str(c.get("text") or "") for c in row.get("claims") or [])
    text = re.sub(r"\[(?:fact|calc)-[^\]]*\]", " ", text)
    return re.sub(r"\((?:LOINC|SNOMED|RxNorm|CVX|code)\s[^)]*\)", " ", text)


def dates(text: str) -> set[str]:
    found = set(re.findall(r"\b\d{4}-\d\d-\d\d\b", text))
    names = "|".join(m[:3] for m in MONTHS)
    for m, d, y in re.findall(rf"\b({names})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", text, re.I):
        found.add(f"{y}-{[x[:3] for x in MONTHS].index(m.lower()) + 1:02d}-{int(d):02d}")
    return found


def numbers(text: str) -> list[str]:
    return re.findall(r"(?<![\w.-])\d+(?:\.\d+)?(?![\w-]|\.\d)", re.sub(r"\d{4}-\d\d-\d\d", " ", text))


def has_value(text: str, value: float) -> bool:
    for token in numbers(text.replace("/", " ")):
        places = len(token.partition(".")[2])
        if abs(float(token) - value) < 1e-9 or (abs(float(token) - round(value, places)) < 1e-9 and (places or value >= 20)):
            return True
    return False


def named(text: str, name: str) -> bool:
    return any(a.lower() in text.lower() for a in [name, *ALIASES.get(name, [])])


def grade(q: dict[str, Any], row: dict[str, Any]) -> str:
    truth, kind, state = q["truth"], q["kind"], row["answer_state"]
    absent = kind == "absent" or truth.get("yes") is False
    if state == "no_data":
        return "correct" if absent else "wrong"
    if state != "grounded":
        return "no_answer"
    text, items = text_of(row), len(row.get("claims") or [])
    listed = items > MAX_ITEMS

    if kind == "absent":
        return "correct" if re.search(NEGATIVE, text, re.I) else "wrong"
    if kind == "yesno":
        sentences = [s for s in re.split(r"(?<=[.;])\s+(?=[A-Z])", text) if any(named(s, n) for n in truth["names"])]
        if absent:
            if re.search(NEGATIVE, text, re.I):
                return "correct"
            if not sentences:
                return "incomplete" if listed else "wrong"
            stopped = all(re.search(r"completed|stopped|past|previous", s, re.I) for s in sentences)
            return ("incomplete" if listed else "correct") if stopped else "wrong"
        if not sentences:
            return "no_answer" if row["mode"] == "code" else "wrong"
        if all(re.search(NEGATIVE, s, re.I) for s in sentences):
            return "wrong"
        if truth["past"] and all(re.search(r"completed", s, re.I) and not re.search(r"active", s, re.I) for s in sentences):
            return "wrong"
        return "incomplete" if listed else "correct"
    if kind == "set":
        hits = sum(named(text, n) for n in truth["names"])
        return "correct" if hits == len(truth["names"]) else "incomplete" if hits else "wrong"
    if kind == "direction":
        up, down = bool(re.search(UP, text, re.I)), bool(re.search(DOWN, text, re.I))
        if not up and not down:
            return "incomplete" if listed else "wrong"
        right = up if truth["way"] == "up" else down
        return "correct" if right and up != down else "wrong"
    if kind == "value":
        hits = [has_value(text, v) for v in truth["values"]]
        ok = all(hits)
        if any(hits) and not ok:
            return "incomplete"
    elif kind == "date":
        ok = truth["date"] in dates(text)
    else:
        ok = str(truth["number"]) in numbers(text)
    if ok:
        return "incomplete" if listed else "correct"
    # Quoted records that miss the point: nothing false is said. Another test's value or an
    # age that was not asked for does mislead, so computed code answers can still be wrong.
    return "no_answer" if row["mode"] == "code" and row["answer_source"] != "code_computed" else "wrong"


def sign_test(a: int, b: int) -> float:
    n = a + b
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, k) for k in range(min(a, b) + 1)) / 2**n)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--split")
    parser.add_argument("--show", help="mode:outcome, e.g. hybrid:wrong")
    args = parser.parse_args()
    questions = {q["id"]: q for q in json.loads((ROOT / "tests" / "ablation_set.json").read_text(encoding="utf-8"))["questions"]
                 if args.split in (None, q["split"])}
    rows = {m: {r["id"]: r for r in map(json.loads, (args.run / f"{m}.jsonl").read_text(encoding="utf-8").splitlines())
                if r["id"] in questions} for m in MODES if (args.run / f"{m}.jsonl").exists()}
    graded = {m: {i: grade(questions[i], r) for i, r in rs.items()} for m, rs in rows.items()}

    if args.show:
        mode, outcome = args.show.split(":")
        for i, got in graded[mode].items():
            if got == outcome:
                q, r = questions[i], rows[mode][i]
                print(f"{i} {q['patient_id']} [{q['category']}] {q['question']}\n   key {q['truth']}\n   {r['answer_state']}/"
                      f"{r['answer_source']} plan={[(p['resource_type'], p['filter_code']) for p in r['plan'] or []]}\n   "
                      f"{str(r['final_answer'])[:420]}")
        return

    summary: dict[str, Any] = {}
    for m in graded:
        c = Counter(graded[m].values())
        ms = [r["ms"] for r in rows[m].values()]
        n = len(graded[m])
        summary[m] = {"n": n, **{k: c[k] for k in ("correct", "incomplete", "no_answer", "wrong")},
                      "correct_pct": round(100 * c["correct"] / n, 1), "wrong_pct": round(100 * c["wrong"] / n, 1),
                      "ms_p50": int(median(ms)), "ms_p95": sorted(ms)[int(0.95 * (n - 1))]}
        print(m, summary[m])
    by_category: dict[str, Any] = {}
    print(f"\n{'correct (wrong)':34s}" + "".join(f"{m:>14s}" for m in graded))
    for category in sorted({q["category"] for q in questions.values()}):
        ids = [i for i, q in questions.items() if q["category"] == category]
        by_category[category] = {m: {"n": len(ids), "correct": sum(graded[m].get(i) == "correct" for i in ids),
                                     "wrong": sum(graded[m].get(i) == "wrong" for i in ids)} for m in graded}
        print(f"{category:30s}{len(ids):4d}" + "".join(
            f"{v['correct']:>9d} ({v['wrong']})" for v in by_category[category].values()))
    paired = {}
    for other in ("code", "model"):
        if other in graded and "hybrid" in graded:
            both = set(graded["hybrid"]) & set(graded[other])
            better = sum(graded["hybrid"][i] == "correct" != graded[other][i] for i in both)
            worse = sum(graded[other][i] == "correct" != graded["hybrid"][i] for i in both)
            paired[f"hybrid_vs_{other}"] = {"hybrid_only_correct": better, f"{other}_only_correct": worse,
                                            "sign_test_p": sign_test(better, worse)}
    print("\n", paired)
    name = f"summary_{args.split or 'all'}.json"
    (args.run / name).write_text(json.dumps({"summary": summary, "by_category": by_category, "paired": paired,
                                             "outcomes": graded}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
