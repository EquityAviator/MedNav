"""Derived facts: the maths the model must never do (hybrid design H1).

A small model gets dates and arithmetic wrong (measured 2026-12-19: MedGemma
called a patient born 1985-06-15 "38 years old" in December 2026). Code computes
ages, series statistics, counts and "latest" from the typed values of retrieved
facts, and states each result as a sentence the model may cite as ``calc-N``.

Each derived fact keeps the ids of the record facts it was computed from, so a
claim that cites it is still traceable to FHIR resources, and the verifier
checks the claim's numbers against the derived sentence plus those facts.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from app.verifier.claims import fact_id_for_index

DERIVED_ID_PREFIX = "calc-"


def derived_id_for_index(index: int) -> str:
    return f"{DERIVED_ID_PREFIX}{index + 1}"


def _fmt(value: float, decimals: int) -> str:
    text = f"{value:.{decimals}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _decimals(*values: float) -> int:
    """Decimal places to show: as many as the most precise input, at most 3."""
    places = 0
    for value in values:
        text = repr(float(value))
        if "e" in text:
            return 3
        fraction = text.split(".", 1)[1].rstrip("0") if "." in text else ""
        places = max(places, len(fraction))
    return min(places, 3)


def _quantity(value: float, unit: str, decimals: int) -> str:
    return f"{_fmt(value, decimals)} {unit}".strip()


def age_in_years(birth: date, today: date) -> int:
    years = today.year - birth.year
    if (today.month, today.day) < (birth.month, birth.day):
        years -= 1
    return years


def _parse_date(text: Any) -> date | None:
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _patient_ages(facts: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index, fact in enumerate(facts):
        data = fact.get("data") or {}
        if fact.get("source_type") != "Patient" or not data.get("birth_date"):
            continue
        birth = _parse_date(data["birth_date"])
        if birth is None or birth > today:
            continue
        years = age_in_years(birth, today)
        out.append({
            "kind": "age",
            "text": f"Age as of {today.isoformat()}: {years} years (born {birth.isoformat()}).",
            "fact_ids": [fact_id_for_index(index)],
        })
    return out


def _at_date(members: list[tuple[int, dict[str, Any]]], when: str) -> list[tuple[int, dict[str, Any]]]:
    return [m for m in members if m[1]["date"] == when]


def _end_text(entries: list[tuple[int, dict[str, Any]]], unit: str, places: int) -> str:
    """"7.1 % on 2026-10-01", or every value when several results share that date."""
    when = entries[0][1]["date"]
    if len(entries) == 1:
        return f"{_quantity(entries[0][1]['value'], unit, places)} on {when}"
    values = ", ".join(_quantity(m[1]["value"], unit, places) for m in entries)
    return f"{len(entries)} results on {when} ({values})"


def _observation_series(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str], list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    undated: dict[tuple[str, str, str], int] = defaultdict(int)
    for index, fact in enumerate(facts):
        data = fact.get("data") or {}
        if fact.get("source_type") != "Observation" or data.get("value") is None:
            continue
        key = (data.get("system", ""), data["code"], data.get("unit", ""))
        if data.get("date"):
            groups[key].append((index, data))
        else:
            undated[key] += 1

    displays: dict[str, int] = defaultdict(int)
    for members in groups.values():
        displays[members[0][1].get("display") or members[0][1]["code"]] += 1

    out: list[dict[str, Any]] = []
    for key, members in groups.items():
        unit = key[2]
        # Stable sort: equal dates keep record order.
        members = sorted(members, key=lambda m: m[1]["date"])
        name = members[0][1].get("display") or members[0][1]["code"]
        if displays[name] > 1 and key[1] != name:
            name += f" ({key[0] or 'code'} {key[1]})"  # two different tests share a display name
        if not unit:
            name += " (no unit recorded)"
        places = _decimals(*(m[1]["value"] for m in members))
        first = _at_date(members, members[0][1]["date"])
        last = _at_date(members, members[-1][1]["date"])
        note = ""
        if undated.get(key):
            note = f" {undated[key]} more result(s) have no date and are not included."

        if len(members) == 1:
            dated = "dated " if undated.get(key) else ""
            text = (f"Only one {dated}{name} result is on record: {_end_text(first, unit, places)}. "
                    "No trend can be computed from a single result.")
            out.append({"kind": "series", "text": text + note, "fact_ids": [fact_id_for_index(first[0][0])]})
            continue
        if first[0][1]["date"] == last[0][1]["date"]:
            text = (f"{name}: {_end_text(first, unit, places)}. "
                    "No trend can be computed from results on a single date.")
            ids = [fact_id_for_index(m[0]) for m in first[:6]]
            out.append({"kind": "series", "text": text + note, "fact_ids": ids})
            continue

        low_i, low = min(members, key=lambda m: m[1]["value"])
        high_i, high = max(members, key=lambda m: m[1]["value"])
        text = (
            f"{name}: {len(members)} results from {first[0][1]['date']} to {last[0][1]['date']}. "
            f"Earliest {_end_text(first, unit, places)}; latest {_end_text(last, unit, places)}. "
        )
        if len(first) == 1 and len(last) == 1:
            delta = last[0][1]["value"] - first[0][1]["value"]
            if abs(delta) < 10 ** -(places + 1):
                text += "From earliest to latest it is unchanged. "
            else:
                word = "increased" if delta > 0 else "decreased"
                text += f"From earliest to latest it {word} by {_quantity(abs(delta), unit, places)}. "
        else:
            text += "No single change is computed because several results share an end date. "
        text += (f"Lowest {_quantity(low['value'], unit, places)} on {low['date']}; "
                 f"highest {_quantity(high['value'], unit, places)} on {high['date']}.")
        ends = [m[0] for m in first[:3]] + [m[0] for m in last[:3]]
        ids = list(dict.fromkeys(fact_id_for_index(i) for i in (*ends, low_i, high_i)))
        out.append({"kind": "series", "text": text + note, "fact_ids": ids})
    return out


def _type_counts(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_type: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for index, fact in enumerate(facts):
        source_type = str(fact.get("source_type") or "")
        if source_type in ("", "Patient"):
            continue
        by_type[source_type].append((index, str((fact.get("data") or {}).get("date") or "")))

    out: list[dict[str, Any]] = []
    for source_type, members in by_type.items():
        if len(members) < 2:
            continue
        if source_type == "Observation":
            codes = {(facts[i].get("data") or {}).get("code") for i, _ in members}
            if len(codes) < 2:
                continue  # one test: its series sentence already says how many
        dated = sorted((m for m in members if m[1]), key=lambda m: m[1])
        text = f"{len(members)} {source_type} records were retrieved"
        ids: list[str] = []
        if dated:
            text += f", dated {dated[0][1]} to {dated[-1][1]}; the most recent is dated {dated[-1][1]}"
            ids = list(dict.fromkeys([fact_id_for_index(dated[0][0]), fact_id_for_index(dated[-1][0])]))
        else:
            ids = [fact_id_for_index(members[0][0])]
        out.append({"kind": "count", "text": text + ".", "fact_ids": ids})
    return out


def derive_facts(facts: list[dict[str, Any]], *, today: date) -> list[dict[str, Any]]:
    """Ages, observation series and record counts, each citable as ``calc-N``."""
    facts = [f if isinstance(f, dict) else {} for f in facts]
    derived = _patient_ages(facts, today) + _observation_series(facts) + _type_counts(facts)
    for index, item in enumerate(derived):
        item["id"] = derived_id_for_index(index)
    return derived
