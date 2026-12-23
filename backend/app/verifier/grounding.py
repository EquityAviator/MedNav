"""Does a claim say what its cited records say? (closed-world, deterministic)

The earlier checker asked whether a claim's numbers, dates and units appeared
*somewhere* in the cited facts. That let through swapped dates, reversed trends
and any invented lowercase word ("asthma", "insulin"). This module instead:

1. **Closed vocabulary.** Every word must come from a cited record, a known alias
   of one (HbA1c = Hemoglobin A1c), or a short list of clinically empty words.
   Unknown words are rejected, so a new invention needs no new rule.
2. **Binding.** Each value, date, code and status is attached to the thing it
   describes, and one single record must carry all of them together.
3. **Relations.** Latest/highest, direction of change, counts, date roles
   (onset vs ordered), negation, cause and "is taking" are each checked against
   the typed record, never against the presence of a word.

It is deliberately strict: a claim it cannot confirm is rejected, and the agent
then retries once or shows the code-read answer. It parses English claims with
rules, so it is a strong filter and not a proof of truth.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# --- word lists --------------------------------------------------------------

# Words with no clinical content. Adding a word here makes it sayable without
# evidence, so nothing that asserts a finding, cause, degree or advice belongs.
NEUTRAL = frozenset("""
a an the this that these those their his her he she him they them it its patient patients who
which what when where and or also as at by for from in into of on to with within per via such
is are was were be been being has have had do does did can record records recorded shown shows
show showed showing listed list lists documented noted states stated include includes included
including contain contains available exist exists there value values level levels result results
reading readings measurement measurements measured date dates dated time status code codes coded
identified identify identifier id ids resource resources fhir type types name named entry entries
data information detail details following used use answer answers question questions support
supports supported attached assigned history year years old age aged birth born gender mrn
recent now occurred unit units loinc snomed ct rxnorm icd cvx clinical medical yes one
identity chart file about between component components went came
""".split())

_OBS, _COND, _ALLERGY = {"Observation"}, {"Condition"}, {"AllergyIntolerance"}
_MED = {"MedicationRequest", "MedicationStatement"}
_ENC, _IMM, _PROC = {"Encounter"}, {"Immunization"}, {"Procedure"}

# Words that name a kind of record: allowed only when a record of that kind is cited.
TYPE_WORDS: dict[str, set[str]] = {
    **dict.fromkeys(("lab", "labs", "laboratory", "test", "tests", "observation"), _OBS),
    **dict.fromkeys(("condition", "diagnosis", "diagnoses", "diagnosed", "problem"), _COND),
    **dict.fromkeys(("medication", "medicine", "drug", "prescription", "prescribed", "taking", "takes",
                     "take", "order", "ordered", "authored", "request", "medicationrequest",
                     "medicationstatement"), _MED),
    **dict.fromkeys(("allergy", "allergies", "allergic", "intolerance", "allergyintolerance"), _ALLERGY),
    **dict.fromkeys(("encounter", "visit", "seen"), _ENC),
    **dict.fromkeys(("immunization", "vaccination", "vaccine", "vaccinated"), _IMM),
    **dict.fromkeys(("procedure", "performed"), _PROC),
    **dict.fromkeys(("report", "diagnosticreport"), {"DiagnosticReport"}),
}
# Type words that assert what a named thing *is* ("taking X", "allergic to X").
_ASSERTING = {
    "condition", "diagnosis", "diagnoses", "diagnosed", "problem", "medication", "medicine", "drug",
    "prescription", "prescribed", "taking", "takes", "take", "allergy", "allergies", "allergic",
    "intolerance", "immunization", "vaccination", "vaccine", "vaccinated", "procedure",
}
_ORDER_WORDS = {"order", "ordered", "authored", "prescribed", "request"}
_VERBS = {"is", "are", "was", "were", "has", "have", "had", "be", "been", "does", "did", "do", "can"}

STATUS_WORDS = frozenset("""
active inactive resolved remission recurrence relapse completed stopped discontinued cancelled
canceled draft on-hold abnormal normal high low elevated critical controlled uncontrolled improved
worsened worsening stable severe mild moderate confirmed unconfirmed provisional refuted suspected
chronic acute final preliminary finished entered-in-error
""".split())
_NOT_CURRENT = {"resolved", "inactive", "remission", "stopped", "completed", "cancelled", "canceled",
                "discontinued", "refuted", "entered-in-error", "draft", "on-hold"}

_NEGATIONS = {"no", "not", "never", "none", "without", "denies", "denied", "negative", "absent",
              "neither", "nor", "cannot"}
_COMPUTE = {"shown", "computed", "compute", "calculated", "calculate", "determined", "determine"}
_CAUSAL = {"because", "so"}  # sayable only about why something was not computed

_UP = {"increased", "increase", "increasing", "rose", "risen", "rising", "up", "higher", "climbed"}
_DOWN = {"decreased", "decrease", "decreasing", "fell", "fallen", "falling", "down", "lower",
         "dropped", "drop", "declined", "decline", "reduced"}
_CHANGE = {"change", "changed", "trend"}
_LATEST, _EARLIEST = {"latest", "newest", "last"}, {"earliest", "first", "oldest"}
_HIGHEST, _LOWEST = {"highest", "maximum", "peak"}, {"lowest", "minimum"}
_SUPERLATIVE = _LATEST | _EARLIEST | _HIGHEST | _LOWEST
_CURRENT = {"current", "currently"}
_PLURAL = {"multiple", "several", "both"}
_ONLY = {"only", "single"}

# What a date is said to be -> the record's own labels that make it true.
_ROLES: dict[str, set[str]] = {
    **dict.fromkeys(("onset", "began", "begun", "started", "start", "starting", "since", "diagnosed"),
                    {"onset", "from", "effective"}),
    **dict.fromkeys(("ended", "end", "ending", "finished", "until"), {"to", "abated"}),
    **dict.fromkeys(("abated", "resolved"), {"abated"}),
    **dict.fromkeys(("authored", "ordered", "prescribed", "written"), {"authored", "ordered"}),
    **dict.fromkeys(("given", "administered", "vaccinated"), {"given"}),
    "performed": {"performed"},
    **dict.fromkeys(("born", "birth"), {"born"}),
}
_END_WORDS = {"ended", "end", "ending", "until", "abated"}

_NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
_COUNT_NOUNS: dict[str, set[str] | None] = {
    "result": _OBS, "value": _OBS, "reading": _OBS, "measurement": _OBS, "observation": _OBS, "test": _OBS,
    "lab": _OBS, "record": None, "entry": None, "visit": _ENC, "encounter": _ENC, "medication": _MED,
    "medicationrequest": _MED, "prescription": _MED, "order": _MED, "condition": _COND, "diagnosis": _COND,
    "diagnoses": _COND, "problem": _COND, "allergy": _ALLERGY, "allergies": _ALLERGY,
    "immunization": _IMM, "procedure": _PROC,
}

# --- text normalisation ------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"), 1)}
_MONTH_RE = "|".join(f"{m}|{m[:3]}" for m in _MONTHS)
_MDY_RE = re.compile(rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.IGNORECASE)
_DMY_RE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_RE})\.?,?\s+(\d{{4}})\b", re.IGNORECASE)
_MY_RE = re.compile(rf"\b({_MONTH_RE})\.?,?\s+(\d{{4}})\b", re.IGNORECASE)

_ALIASES = [(re.compile(p, re.IGNORECASE), r) for p, r in (
    (r"\bhaemoglobin\b", "hemoglobin"),
    (r"(?<![\w-])(?:hb\s?a1c|hgb\s?a1c|glycated hemoglobin|(?<!hemoglobin )a1c)(?![\w-])", "hemoglobin a1c"),
    (r"\bblood (?:sugar|glucose)\b", "glucose"),
    (r"(?<![\w-])e?gfr(?![\w-])", "glomerular filtration rate"),
    (r"(?<![\w-])flu(?![\w-])", "influenza"),
    (r"(?<![\w-])shingles(?![\w-])", "zoster"),
    (r"\bhigh blood pressure\b", "hypertension"),
    (r"\bbp\b", "blood pressure"),
    (r"\b(?:the )?most recent\b", "latest"),
    (r"\bas well as\b", "and"),
    (r"\bcan't\b|\bcan not\b", "cannot"),
    (r"n't\b", " not"),
)]


def _month(name: str) -> int:
    return next(i for m, i in _MONTHS.items() if m.startswith(name.lower()[:3]))


def _normalize(text: str) -> str:
    text = _MDY_RE.sub(lambda m: f"{m[3]}-{_month(m[1]):02d}-{int(m[2]):02d}", text)
    text = _DMY_RE.sub(lambda m: f"{m[3]}-{_month(m[2]):02d}-{int(m[1]):02d}", text)
    text = _MY_RE.sub(lambda m: f"{m[2]}-{_month(m[1]):02d}", text)
    text = text.replace("’", "'")
    for pattern, replacement in _ALIASES:
        text = pattern.sub(replacement, text)
    return text


def canonical_number(token: str) -> str:
    """7.0 and 7 are the same value; 7.10 and 7.1 too."""
    token = token.replace(",", "")
    if "." in token:
        token = token.rstrip("0").rstrip(".")
    token = token.lstrip("0") or "0"
    return f"0{token}" if token.startswith(".") else token


_KNOWN_UNITS = ("mg/dL", "mmol/L", "mEq/L", "ng/mL", "µg/mL", "ug/mL", "IU/L", "U/L", "mm[Hg]", "mmHg", "bpm",
                "kg/m2", "g/dL", "pg/mL", "mL/min", "/min", "kg", "cm", "mg", "mcg", "g", "mL", "dL", "°C",
                "%", "years", "year")


def _unit_key(unit: str) -> str:
    key = re.sub(r"[\[\]{}\s]", "", unit).lower()
    return "years" if key == "year" else key


@dataclass
class Token:
    kind: str  # word, number, quantity, date, code, id, symbol
    value: str
    start: int
    end: int
    unit: str = ""
    time: str = ""


class Scanner:
    """Splits text into typed tokens, so digits in a date or code are never "numbers"."""

    def __init__(self, units: set[str], ids: set[str]):
        unit_re = "|".join(re.escape(u) for u in sorted({*_KNOWN_UNITS, *units}, key=len, reverse=True) if u)
        id_re = "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True) if len(i) > 3 or "-" in i)
        parts = [rf"(?P<id>(?<![\w-])(?:{id_re})(?![\w-]))"] if id_re else []
        parts += [
            r"(?P<date>(?<![\w-])(?:19|20)\d\d-\d\d(?:-\d\d(?P<time>T[\d:.]+(?:Z|[+-]\d\d:\d\d)?)?)?(?![\d-]))",
            rf"(?P<quantity>(?<![\w.-])(?P<qnum>\d{{1,3}}(?:,\d{{3}})+|\d+(?:\.\d+)?)\s?-?(?P<unit>{unit_re})(?![A-Za-z]))",
            r"(?P<code>(?<![\w.-])(?:\d{1,7}-\d|\d{5,18})(?![\w-]))",
            r"(?P<number>(?<![\w.])\d{1,3}(?:,\d{3})+(?!\d)|(?<![\w.])\d+(?:\.\d+)?)",
            r"(?P<word>[^\W\d_](?:[\w'-]*\w)?)",
            r"(?P<symbol>[<>≤≥~≈±])",
        ]
        self._re = re.compile("|".join(parts), re.IGNORECASE)

    def scan(self, text: str) -> list[Token]:
        tokens: list[Token] = []
        for m in self._re.finditer(text):
            kind = str(m.lastgroup) if m.lastgroup not in ("time", "qnum", "unit") else ""
            kind = next(k for k in ("id", "date", "quantity", "code", "number", "word", "symbol")
                        if k in m.re.groupindex and m.group(k) is not None)
            if kind == "quantity":
                tokens.append(Token(kind, canonical_number(m["qnum"]), m.start(), m.end(), _unit_key(m["unit"])))
            elif kind == "number":
                raw = m["number"]
                if re.fullmatch(r"(?:19|20)\d\d", raw):
                    tokens.append(Token("date", raw, m.start(), m.end()))
                else:
                    tokens.append(Token(kind, canonical_number(raw), m.start(), m.end()))
            elif kind == "date":
                tokens.append(Token(kind, m["date"][:10], m.start(), m.end(), time=m["time"] or ""))
            else:
                value = m.group(kind).lower()
                if kind == "word":
                    value = re.sub(r"'s$|'$", "", value)
                tokens.append(Token(kind, value, m.start(), m.end()))
        return tokens


def _forms(word: str) -> set[str]:
    """The word and its plain singular/plural forms."""
    forms = {word, word + "s"}
    if word.endswith("s") and len(word) > 3:
        forms.add(word[:-1])
    return forms


def _type_of(word: str) -> set[str] | None:
    return next((TYPE_WORDS[f] for f in (word, word[:-1] if word.endswith("s") else word) if f in TYPE_WORDS), None)


# --- evidence ----------------------------------------------------------------


@dataclass
class Evidence:
    """One record, or one clause of a code-computed fact, that can support a statement."""

    indices: set[int]
    text: str
    words: set[str] = field(default_factory=set)
    quantities: set[tuple[str, str]] = field(default_factory=set)
    numbers: set[str] = field(default_factory=set)
    dates: set[str] = field(default_factory=set)
    codes: set[str] = field(default_factory=set)
    ids: set[str] = field(default_factory=set)
    roles: dict[str, set[str]] = field(default_factory=dict)
    derived: bool = False

    def has_quantity(self, value: str, unit: str) -> bool:
        return (value, unit) in self.quantities if unit else value in self.numbers

    def has_date(self, date: str) -> bool:
        return any(d == date or (len(date) < 10 and d.startswith(date)) for d in self.dates)

    def roles_of(self, date: str) -> set[str]:
        return {r for d, rs in self.roles.items() if d.startswith(date) for r in rs}


_ROLE_RE = re.compile(
    r"\b(onset|abated|recorded|authored|ordered|effective|given|performed|born|from|to)\s+"
    r"(\d{4}-\d\d(?:-\d\d)?)", re.IGNORECASE)
_LABEL_WORDS = {"status", "verification", "verificationstatus", "intent", "interpretation", "reference", "range",
                "criticality", "reaction", "severity", "class", "reason", "dosage", "conclusion", "onset",
                "abated", "effective", "given", "amb", "panel"}
_COMPONENT_RE = re.compile(r"\b(systolic|diastolic)\b[^\d;]{0,40}(\d+(?:\.\d+)?)", re.IGNORECASE)
_DELTA_RE = re.compile(r"\b(increased|decreased) by (\d+(?:\.\d+)?)", re.IGNORECASE)


def _evidence(scanner: Scanner, text: str, indices: set[int], *, derived: bool = False) -> Evidence:
    text = _normalize(text)
    item = Evidence(indices, text, derived=derived)
    for token in scanner.scan(text):
        if token.kind == "word":
            item.words.add(token.value)
            item.words.update(token.value.split("-"))
        elif token.kind == "quantity":
            item.quantities.add((token.value, token.unit))
            item.numbers.add(token.value)
        elif token.kind == "number":
            item.numbers.add(token.value)
        elif token.kind == "date":
            item.dates.add(token.value)
        elif token.kind in ("code", "id"):
            (item.codes if token.kind == "code" else item.ids).add(token.value)
    for role, when in _ROLE_RE.findall(text):
        item.roles.setdefault(when, set()).add(role.lower())
    return item


@dataclass
class Mention:
    """A named thing in the claim and the records it can refer to."""

    indices: set[int]
    first: int
    last: int
    label: str


class ClaimChecker:
    """Checks one claim against the facts it cites. ``reasons`` is empty when supported."""

    def __init__(
        self,
        facts: list[dict[str, Any]],
        cited: list[int],
        derived: list[tuple[str, list[int]]],
    ):
        self.facts = [f if isinstance(f, dict) else {} for f in facts]
        self.cited = cited
        units = {str((f.get("data") or {}).get("unit") or "") for f in self.facts}
        ids = {str(f.get("source_id") or "").lower() for f in self.facts}
        self.scanner = Scanner(units, ids)
        self.types = {i: str(f.get("source_type") or "") for i, f in enumerate(self.facts)}
        self.records = {i: _evidence(self.scanner, str(f.get("fact") or ""), {i}) for i, f in enumerate(self.facts)}
        for i, record in self.records.items():
            record.ids.add(str(self.facts[i].get("source_id") or "").lower())
        self.names = {i: self._name_words(i) for i in self.records}

        self.evidence = [self.records[i] for i in cited]
        self.derived_texts: list[tuple[str, set[int]]] = []
        self.deltas: list[tuple[str, str, set[int]]] = []  # direction, amount, records
        for text, underlying in derived:
            owners = set(underlying)
            self.derived_texts.append((_normalize(text).lower(), owners))
            for clause in re.split(r";\s|(?<=[.!?])\s+", text):
                for direction, amount in _DELTA_RE.findall(clause):
                    self.deltas.append((direction.lower(), canonical_number(amount), owners))
                self.evidence.append(_evidence(self.scanner, _DELTA_RE.sub(r"\1", clause), owners, derived=True))
        # The patient is the same person in every record of this chart.
        self.patient = [self.records[i] for i, t in self.types.items() if t == "Patient"]
        self.vocabulary: set[str] = set()
        for item in (*self.evidence, *self.patient):
            self.vocabulary |= item.words
        self.cited_types = {self.types[i] for i in cited}

    # -- building blocks --

    def _name_words(self, index: int) -> set[str]:
        fact = self.facts[index]
        if self.types[index] == "Patient":
            return set()  # "the patient" is never what a value describes
        name = str((fact.get("data") or {}).get("name") or "")
        tokens = self.scanner.scan(_normalize(name or str(fact.get("fact") or "")))
        words = {p for t in tokens if t.kind == "word" for p in (t.value, *t.value.split("-"))}
        skip = NEUTRAL | set(_ROLES) | {"systolic", "diastolic"}
        if not name:
            skip = skip | _LABEL_WORDS | STATUS_WORDS
        return {w for w in words if len(w) > 1 and w not in skip and _type_of(w) is None}

    def _same_thing(self, indices: set[int]) -> set[int]:
        """All retrieved records of the same test/condition/drug as ``indices``."""
        def key(i: int) -> Any:
            code = (self.facts[i].get("data") or {}).get("code")
            return (self.types[i], code or frozenset(self.names[i]))
        keys = {key(i) for i in indices}
        return {i for i in self.records if key(i) in keys}

    def _date_of(self, index: int) -> str:
        data = self.facts[index].get("data") or {}
        if data.get("date"):
            return str(data["date"])
        dates = [d for d in self.records[index].dates if len(d) == 10]
        return max(dates) if dates else ""

    def _value_of(self, index: int) -> tuple[float, str] | None:
        data = self.facts[index].get("data") or {}
        if data.get("value") is not None:
            return float(data["value"]), _unit_key(str(data.get("unit") or ""))
        quantities = self.records[index].quantities
        if len(quantities) == 1:
            value, unit = next(iter(quantities))
            return float(value), unit
        return None

    # -- the check --

    def check(self, text: str) -> list[str]:
        self.reasons: list[str] = []
        self.text = _normalize(text)
        self._check_vocabulary(self.scanner.scan(self.text))
        if self.reasons:  # nothing to bind an unknown word or value to; keep the feedback short
            return list(dict.fromkeys(self.reasons))
        carried: set[int] | None = None
        for start, end in self._sentences(self.text):
            self.tokens = [t for t in self.scanner.scan(self.text[:end]) if t.start >= start]
            if not self.tokens:
                continue
            self.start = start
            self._find_mentions(carried)
            self._check_values()
            self._check_components()
            self._check_status()
            self._check_kinds()
            self._check_superlatives()
            self._check_change()
            self._check_counts()
            self._check_negation()
            self._check_relations()
            named = [m for m in self.mentions if not {self.types[i] for i in m.indices} <= {"Patient"}]
            if named:
                carried = named[-1].indices
        return list(dict.fromkeys(self.reasons))

    @staticmethod
    def _sentences(text: str) -> list[tuple[int, int]]:
        cuts = [0, *(m.end() for m in re.finditer(r"[.!?;]\s+", text)), len(text)]
        return [(a, b) for a, b in zip(cuts, cuts[1:], strict=False) if b > a]

    def _fail(self, reason: str) -> None:
        self.reasons.append(reason)

    def _check_vocabulary(self, tokens: list[Token]) -> None:
        numbers = {n for e in self.evidence for n in e.numbers}
        amounts = {a for _, a, _ in self.deltas}
        dates = [e for e in (*self.evidence, *self.patient) if e.dates]
        units = {u for e in self.evidence for _, u in e.quantities}
        for position, token in enumerate(tokens):
            if token.kind == "word":
                if not self._word_known(token.value):
                    kind = "status or interpretation" if token.value in STATUS_WORDS else "term"
                    self._fail(f"unsupported {kind}: {token.value}")
            elif token.kind == "symbol":
                if not any(token.value in e.text for e in self.evidence):
                    self._fail(f"unsupported comparison: {token.value}")
            elif token.kind in ("number", "quantity"):
                if token.unit and token.unit not in units:
                    self._fail(f"unsupported unit: {token.unit}")
                known = token.value in numbers or token.value in amounts
                if not known and self._count_noun(tokens, position) is None:
                    self._fail(f"unsupported number: {token.value}")
            elif token.kind == "date":
                if not any(e.has_date(token.value) for e in dates):
                    self._fail(f"unsupported date: {token.value}")
                elif token.time and not any(token.time.lower() in e.text.lower() for e in dates):
                    self._fail(f"unsupported time: {token.time}")
            elif token.kind == "code":
                if not any(token.value in e.codes or token.value in e.numbers for e in self.evidence):
                    self._fail(f"unsupported code: {token.value}")
            elif token.kind == "id" and not any(token.value in e.ids for e in (*self.evidence, *self.patient)):
                self._fail(f"record not cited: {token.value}")

    def _word_known(self, word: str) -> bool:
        if "-" in word and word not in self.vocabulary and word not in STATUS_WORDS:
            return all(self._word_known(p) for p in word.split("-") if p and not p.isdigit())
        types = _type_of(word)
        if types is not None:
            return bool(types & self.cited_types) or "" in self.cited_types or bool(_forms(word) & self.vocabulary)
        if word in _COMPUTE - NEUTRAL:
            return "computed" in self.vocabulary
        if word in STATUS_WORDS:
            return word in self.vocabulary
        handled = (NEUTRAL | _NEGATIONS | _UP | _DOWN | _CHANGE | _SUPERLATIVE | _CURRENT | _PLURAL | _ONLY
                   | _CAUSAL | set(_ROLES) | set(_NUMBER_WORDS) | {"unchanged", "ranged"})
        return bool(_forms(word) & (handled | self.vocabulary))

    # -- what is each value about? --

    def _find_mentions(self, carried: set[int] | None) -> None:
        owners: dict[str, set[int]] = {}
        pool = set(self.cited)
        for i in pool:
            for word in self.names[i]:
                owners.setdefault(word, set()).add(i)
        encounters = {i for i in pool if self.types[i] == "Encounter"}
        patients = {i for i, t in self.types.items() if t == "Patient"}
        self.mentions: list[Mention] = []
        # "It was ..." continues the last subject; "The latest observation ..." does not.
        fresh = any(t.kind == "word" and _type_of(t.value) and t.value not in _ORDER_WORDS for t in self.tokens)
        self.carried = None if fresh else carried
        for position, token in enumerate(self.tokens):
            if token.kind != "word":
                continue
            found = next((owners[f] for f in sorted(_forms(token.value)) if f in owners), None)
            if found is None and encounters and _type_of(token.value) == _ENC:
                found = encounters
            if found is None and patients and token.value in ("born", "birth"):
                found = patients
            if found is None:
                continue
            last = self.mentions[-1] if self.mentions else None
            gap = self.tokens[last.last + 1 : position] if last else []
            joined = all(t.kind == "number" or t.value in ("type", "of", "in", "a", "an") or _type_of(t.value) == _ENC
                         for t in gap)
            if last and joined and len(gap) <= 2 and last.indices & found:
                last.indices = last.indices & found
                last.last = position
                last.label += f" {token.value}"
            else:
                self.mentions.append(Mention(set(found), position, position, token.value))

    def _about(self, position: int) -> Mention | None:
        """The named thing a token describes: nearest before it, else the next one after."""
        token = self.tokens[position]
        for mention in self.mentions:
            if mention.first == position + 1 and token.kind in ("quantity", "number"):
                if self.text[token.end : self.tokens[position + 1].start].isspace():
                    return mention  # "96 mg/dL glucose"
        before = [m for m in self.mentions if m.first <= position]
        if before:
            return before[-1]
        after = [m for m in self.mentions if m.first > position]
        return after[0] if after else None

    def _subject(self, position: int) -> set[int] | None:
        mention = self._about(position)
        return mention.indices if mention else self.carried

    def _candidates(self, subject: set[int] | None) -> list[Evidence]:
        pool = [*self.evidence, *(p for p in self.patient if p not in self.evidence)]
        return pool if subject is None else [e for e in pool if e.indices & subject]

    # -- values, dates and codes belong together --

    def _count_noun(self, tokens: list[Token], position: int) -> str | None:
        token = tokens[position]
        if token.kind not in ("number", "word") or token.unit:
            return None
        if position and tokens[position - 1].value in ("type", "stage", "grade", "class"):
            return None
        for following in tokens[position + 1 : position + 5]:
            if following.kind != "word":
                return None
            if following.value in _VERBS or following.value in ("and", "or", "on", "of", "for"):
                return None
            for form in _forms(following.value):
                if form in _COUNT_NOUNS:
                    return form
        return None

    def _is_delta(self, position: int) -> bool:
        before = self.tokens[position - 1].value if position else ""
        after = self.tokens[position + 1].value if position + 1 < len(self.tokens) else ""
        noun = self.tokens[position - 2].value if position > 1 else ""
        return before == "by" or after in _UP | _DOWN or (before == "of" and noun in _UP | _DOWN)

    def _dates_for_values(self) -> dict[int, int]:
        """Pair each value with the date the sentence gives it."""
        pairs: dict[int, int] = {}
        connectors = {"on", "as", "of", "recorded", "measured", "dated", "in", "at", "and", "was", "a", "is",
                      "systolic", "diastolic", "loinc", "code", "with", "authored", "ordered"}
        positions = [i for i, t in enumerate(self.tokens) if t.kind in ("quantity", "number")
                     and not self._is_delta(i) and self._count_noun(self.tokens, i) is None]
        dates = [i for i, t in enumerate(self.tokens) if t.kind == "date"]
        for j, d in enumerate(dates[:-1]):  # "from 8 % to 7.1 % between D1 and D2"
            if d and self.tokens[d - 1].value in ("between", "from") and dates[j + 1] == d + 2:
                ends = [next((i for i in positions if i and self.tokens[i - 1].value == w), None) for w in ("from", "to")]
                if None not in ends:
                    pairs.update({ends[0]: d, ends[1]: dates[j + 1]})
                positions = [i for i in positions if i not in pairs]
        for i in reversed(positions):
            for j in range(i + 1, len(self.tokens)):
                token = self.tokens[j]
                if token.kind == "date":
                    pairs[i] = j
                    break
                if j in positions:  # "7 %, 7 % and 6 % on D": the list shares its date
                    leading = [d for d in dates if d < i and self._about(d) is self._about(i)]
                    if j in pairs and not leading:
                        pairs[i] = pairs[j]
                    break
                if token.kind != "code" and token.kind != "id" and token.value not in connectors:
                    break
            if i in pairs:
                continue
            subject = self._about(i)
            earlier = [d for d in dates if d < i and (self._about(d) is subject or not any(
                m.first < d for m in self.mentions))]
            later = [d for d in dates if d > i and self._about(d) is subject]
            if earlier:
                pairs[i] = earlier[-1]
            elif later:
                pairs[i] = later[0]
        return pairs

    def _check_values(self) -> None:
        self.pairs = self._dates_for_values()
        for i, token in enumerate(self.tokens):
            subject = self._subject(i)
            label = self._label(i)
            if token.kind in ("quantity", "number"):
                if self._is_delta(i):
                    directions = {t.value for t in self.tokens if t.value in _UP | _DOWN}
                    if not any(amount == token.value and (subject is None or owners & subject) and
                               directions & (_UP if direction == "increased" else _DOWN)
                               for direction, amount, owners in self.deltas):
                        self._fail(f"unsupported change: {token.value} {token.unit}".rstrip())
                    continue
                if self._count_noun(self.tokens, i) is not None:
                    continue
                if token.unit == "years":
                    subject = None
                date = self.tokens[self.pairs[i]].value if i in self.pairs else None
                following = self.tokens[i + 1] if i + 1 < len(self.tokens) else None
                record_id = following.value if following is not None and following.kind == "id" else None
                if not any(e.has_quantity(token.value, token.unit) and (date is None or e.has_date(date))
                           and (record_id is None or record_id in e.ids) for e in self._candidates(subject)):
                    when = f" on {date}" if date else ""
                    self._fail(f"no cited record gives {token.value} {token.unit}".rstrip() + f"{label}{when}")
            elif token.kind == "date":
                if self._is_as_of(i) and any(t.unit == "years" for t in self.tokens) and not any(
                        f"as of {token.value}" in t for t, _ in self.derived_texts):
                    self._fail(f"the age was not computed as of {token.value}")
                roles = self._claimed_roles(i)
                paired = i in self.pairs.values()
                matches = [e for e in self._candidates(None if self._is_as_of(i) else subject)
                           if e.has_date(token.value)]
                if not matches:
                    if not paired:
                        self._fail(f"no cited record gives the date {token.value}{label}")
                elif roles and not any(not e.roles_of(token.value) or e.roles_of(token.value) & roles
                                       for e in matches):
                    self._fail(f"the record does not give {token.value} that meaning{label}")
            elif token.kind == "code":
                if not any(token.value in e.codes or token.value in e.numbers for e in self._candidates(subject)):
                    self._fail(f"no cited record gives code {token.value}{label}")
            elif token.kind == "word" and token.value in _END_WORDS:
                if not any(r in ("to", "abated") for e in self._candidates(subject) for rs in e.roles.values()
                           for r in rs):
                    self._fail(f"no end date is recorded{label}")

    def _label(self, position: int) -> str:
        mention = self._about(position)
        return f" for {mention.label}" if mention else ""

    def _is_as_of(self, position: int) -> bool:
        return [t.value for t in self.tokens[max(0, position - 2) : position]] == ["as", "of"]

    def _claimed_roles(self, position: int) -> set[str]:
        for token in reversed(self.tokens[max(0, position - 5) : position]):
            if token.kind != "word":
                break
            if token.value in _ROLES:
                return _ROLES[token.value]
        return set()

    def _check_components(self) -> None:
        """Systolic and diastolic are two values of one record; they must not be swapped."""
        labels = [i for i, t in enumerate(self.tokens) if t.value in ("systolic", "diastolic")]
        slash = re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)\s?/\s?(\d+(?:\.\d+)?)", self.text[self.start :])
        records = [{m.lower(): canonical_number(v) for m, v in _COMPONENT_RE.findall(e.text)} for e in self.evidence]
        records = [r for r in records if len(r) == 2]
        if not records:
            return
        for high, low in slash:
            if not any(r["systolic"] == high and r["diastolic"] == low for r in records):
                self._fail(f"no cited record gives blood pressure {high}/{low}")
        values = [i for i, t in enumerate(self.tokens) if t.kind in ("quantity", "number")
                  and any(t.value in r.values() for r in records)]
        if labels and values:
            pairs = zip(labels, values, strict=True) if len(labels) == len(values) else (
                (min(labels, key=lambda p, v=v: abs(p - v)), v) for v in values)
            for name, value in pairs:
                if not any(r[self.tokens[name].value] == self.tokens[value].value for r in records):
                    self._fail(f"{self.tokens[value].value} is not the {self.tokens[name].value} value")

    # -- status and kind of record --

    def _described(self, position: int) -> Mention | None:
        """For an adjective: the noun right after it ("active diabetes"), else the nearest."""
        for j in range(position + 1, min(position + 5, len(self.tokens))):
            hit = next((m for m in self.mentions if m.first == j), None)
            if hit:
                return hit
            value = self.tokens[j].value
            if self.tokens[j].kind != "word" or value in _VERBS or value in ("and", "or", "but", "which"):
                break
        return self._about(position)

    def _check_status(self) -> None:
        inside = {p for m in self.mentions for p in range(m.first, m.last + 1)}
        for i, token in enumerate(self.tokens):
            if token.value not in STATUS_WORDS or token.kind != "word" or i in inside:
                continue
            mention = self._described(i)
            subject = mention.indices if mention else self.carried
            if not any(token.value in e.words for e in self._candidates(subject)):
                about = f" for {mention.label}" if mention else ""
                self._fail(f"unsupported status or interpretation: {token.value}{about}")
        said = {t.value for t in self.tokens}
        for mention in self.mentions:
            stretch: list[str] = []
            verbs = 0
            for token in reversed(self.tokens[: mention.first]):
                verbs += token.value in _VERBS
                if verbs > 1:
                    break
                stretch.append(token.value)
            after = {t.value for t in self.tokens[mention.last + 1 : mention.last + 4]}
            now = set(stretch) & (_CURRENT | {"taking", "takes", "take"}) or after & {"currently", "current"} or (
                stretch[:1] == ["on"])  # "is on Lisinopril"
            holds = set(stretch) & {"has", "have"}
            records = [i for i in mention.indices if i in self.cited]
            kinds = {self.types[i] for i in records}
            if not records or not (now and kinds & (_MED | _COND | _ALLERGY) or holds and kinds & (_COND | _ALLERGY)):
                continue
            states = [self.records[i].words & _NOT_CURRENT for i in records]
            if all(states) and (now or not said & set().union(*states)):
                self._fail(f"the record says {mention.label} is {', '.join(sorted(set().union(*states)))}")

    def _check_kinds(self) -> None:
        for mention in self.mentions:
            kinds = {self.types[i] for i in mention.indices}
            if "" in kinds or _type_of(mention.label) or mention.label in ("born", "birth"):
                continue
            after = self.tokens[mention.last + 1].value if mention.last + 1 < len(self.tokens) else ""
            if after in _ASSERTING and not (_type_of(after) or set()) & kinds:
                self._fail(f"the record does not list {mention.label} as {after}")  # "metformin intolerance"
            governing = None
            for token in reversed(self.tokens[: mention.first]):
                if token.value in _VERBS or token.value in ("but", "which", "that"):
                    break
                if token.kind == "word" and token.value.rstrip("s") in {a.rstrip("s") for a in _ASSERTING}:
                    governing = token.value
                    break
            if governing is None:
                continue
            nearby = [_type_of(t.value) or set() for t in self.tokens[mention.last + 1 : mention.last + 4]
                      if t.kind == "word"]
            if not (_type_of(governing) or set()) & kinds and not any(n & kinds for n in nearby):
                self._fail(f"the record does not list {mention.label} as {governing}")

    # -- latest, highest, change, counts --

    def _pool(self, position: int, fallback: set[int]) -> set[int]:
        """The records a superlative ranges over: the named test, else that kind of record."""
        ahead = range(position + 1, min(position + 4, len(self.tokens)))
        for j in ahead:
            hit = next((m for m in self.mentions if m.first <= j <= m.last), None)
            if hit:
                return self._same_thing(hit.indices)
        for j in ahead:
            kinds = _type_of(self.tokens[j].value) if self.tokens[j].kind == "word" else None
            if kinds:
                return {i for i, t in self.types.items() if t in kinds}
        mention = self._about(position)
        return self._same_thing(mention.indices if mention else fallback)

    def _check_superlatives(self) -> None:
        words = [i for i, t in enumerate(self.tokens) if t.kind == "word" and t.value in _SUPERLATIVE | _CURRENT]
        for n, i in enumerate(words):
            word = self.tokens[i].value
            stop = words[n + 1] if n + 1 < len(words) else len(self.tokens)
            begin = words[n - 1] + 1 if n else 0
            usable = [j for j, t in enumerate(self.tokens) if t.kind == "date" or (
                t.kind in ("quantity", "number") and t.unit != "years" and not self._is_delta(j)
                and self._count_noun(self.tokens, j) is None)]
            ahead = [j for j in usable if i < j < stop]
            behind = [j for j in usable if begin <= j < i]
            target = ahead[0] if ahead else behind[-1] if behind else None
            subject = self._subject(target) if target is not None else None
            if target is None:
                named = [m for m in self.mentions if i < m.first < stop] or [m for m in self.mentions if m.first < i]
                if not named:
                    continue
                matched = {k for k in named[0].indices if k in self.cited}
            else:
                values = [target]
                if self.tokens[target].kind != "date":
                    for j in ahead[1:]:
                        between = {t.value for t in self.tokens[values[-1] + 1 : j]}
                        if self.tokens[j].kind == "date" or between - {"and"}:
                            break
                        values.append(j)
                for value in values[1:]:
                    if not self._extreme_ok(word, i, value, subject):
                        self._fail(f"not the {word}{self._label(i)}: {self.tokens[value].value}")
                if not self._extreme_ok(word, i, target, subject):
                    self._fail(f"not the {word}{self._label(i)}: {self.tokens[target].value}")
                continue
            pool = self._pool(i, matched)
            if word in _LATEST | _EARLIEST and matched <= pool and not self._is_extreme(word, matched, pool):
                self._fail(f"not the {word}: {named[0].label}")

    def _matching_records(self, position: int, subject: set[int] | None) -> set[int]:
        token = self.tokens[position]
        paired = self.pairs.get(position)
        date = self.tokens[paired].value if paired is not None else None
        out: set[int] = set()
        for i, record in self.records.items():
            if subject is not None and i not in self._same_thing(subject):
                continue
            if token.kind == "date":
                ok = record.has_date(token.value)
            else:
                ok = record.has_quantity(token.value, token.unit) and (date is None or record.has_date(date))
            if ok:
                out.add(i)
        return out

    def _is_extreme(self, word: str, matched: set[int], pool: set[int]) -> bool:
        if word in _LATEST | _EARLIEST:
            dates = [self._date_of(i) for i in pool if self._date_of(i)]
            if not dates:
                return False
            best = max(dates) if word in _LATEST else min(dates)
            return any(self._date_of(i) == best for i in matched & pool)
        values = {i: v for i in pool if (v := self._value_of(i)) is not None}
        for i in matched & set(values):
            rivals = [v for v, unit in values.values() if unit == values[i][1]]
            if values[i][0] == (max(rivals) if word in _HIGHEST else min(rivals)):
                return True
        return False

    def _extreme_ok(self, word: str, word_position: int, position: int, subject: set[int] | None) -> bool:
        if word in _CURRENT:
            named = self._described(word_position)
            kinds = {self.types[i] for i in (named.indices if named else subject or set())}
            if kinds != _OBS:
                return True  # "current medication" is a status, checked there
            word = "latest"
        matched = self._matching_records(position, subject)
        if not matched:
            return False
        pool = self._pool(word_position, matched)
        # "The highest value was 7.9 % on D": the date alone does not decide.
        return self._is_extreme(word, matched, pool)

    def _check_change(self) -> None:
        said = {t.value for t in self.tokens}
        negated = bool(said & _NEGATIONS)
        for i, token in enumerate(self.tokens):
            if token.kind != "word" or token.value not in _UP | _DOWN | _CHANGE | {"unchanged", "ranged"}:
                continue
            subject = self._subject(i)
            texts = [t for t, owners in self.derived_texts if subject is None or owners & subject]
            up, down = any("it increased by" in t for t in texts), any("it decreased by" in t for t in texts)
            if token.value in _UP | _DOWN:
                if not (up if token.value in _UP else down) or (subject is None and up and down):
                    self._fail(f"the computed facts do not say {token.value}{self._label(i)}")
            elif token.value == "unchanged" or (token.value in _CHANGE and negated and not said & _COMPUTE):
                if not any("is unchanged" in t for t in texts):
                    self._fail(f"the computed facts do not say there was no change{self._label(i)}")
            elif token.value in _CHANGE and not negated and not (up or down):
                self._fail(f"no change is computed{self._label(i)}")
        match = re.search(r"\blatest\b.*\bto\b.*\bearliest\b", self.text[self.start :], re.IGNORECASE)
        if match and said & (_UP | _DOWN):
            self._fail("the change is stated backwards")
        self._check_from_to(said)

    def _check_from_to(self, said: set[str]) -> None:
        values = [i for i, t in enumerate(self.tokens) if t.kind in ("quantity", "number")]
        starts = [i for i in values if i and self.tokens[i - 1].value == "from"]
        ends = [i for i in values if i and self.tokens[i - 1].value == "to"]
        for a in starts:
            b = next((e for e in ends if e > a), None)
            if b is None:
                continue
            first, last = float(self.tokens[a].value), float(self.tokens[b].value)
            if said & _UP and last <= first or said & _DOWN and last >= first:
                self._fail("the direction does not match the values")
            before = [self._date_of(i) for i in self._matching_records(a, self._subject(a))]
            after = [self._date_of(i) for i in self._matching_records(b, self._subject(b))]
            if "ranged" in said:
                if first > last:
                    self._fail("the range is stated backwards")
                for position, word in ((a, "lowest"), (b, "highest")):
                    matched = self._matching_records(position, self._subject(position))
                    if not self._is_extreme(word, matched, self._same_thing(matched)):
                        self._fail(f"not the {word}: {self.tokens[position].value}")
            elif not any(x and y and x < y for x in before for y in after):
                self._fail(f"{self.tokens[a].value} was not recorded before {self.tokens[b].value}")

    def _check_counts(self) -> None:
        for i, token in enumerate(self.tokens):
            number = _NUMBER_WORDS.get(token.value) if token.kind == "word" else (
                token.value if token.kind == "number" else None)
            if number is not None:
                noun = self._count_noun(self.tokens, i)
                if noun is None:
                    if token.kind == "word" and number != "1":
                        self._fail(f"unsupported number: {token.value}")
                    continue
                if not self._count_ok(i, number, noun):
                    self._fail(f"the record does not show {token.value} {noun}(s){self._label(i)}")
            elif token.kind == "word" and token.value in _ONLY:
                subject = self._subject(i)
                if not any(("only one" in t or "single" in t) and (subject is None or owners & subject)
                           for t, owners in self.derived_texts):
                    self._fail(f"unsupported: {token.value}{self._label(i)}")
            elif token.kind == "word" and token.value in _PLURAL and len(self.cited) < 2:
                self._fail(f"unsupported: {token.value}")

    def _count_ok(self, position: int, number: str, noun: str) -> bool:
        end = next(j for j in range(position + 1, len(self.tokens)) if _forms(self.tokens[j].value) & {noun})
        linked = {t.value for t in self.tokens[end + 1 : end + 2]} & {"of", "for"}
        near = [m for m in self.mentions if m.first < end or (linked and m.first <= end + 3)]
        subject = near[-1].indices if near else None
        kinds = _COUNT_NOUNS[noun]
        between = {t.value for t in self.tokens[position + 1 : position + 5]} & STATUS_WORDS
        for text, owners in self.derived_texts:
            if (subject is None or owners & subject) and not between and re.search(
                    rf"\b{number} (?:more )?(?:\w+ )?(?:result|record)", text):
                return True
        pool = self._same_thing(subject) if subject else set(self.records)
        total = [i for i in pool if (kinds is None or self.types[i] in kinds)
                 and between <= self.records[i].words]
        return len(total) == int(float(number))

    # -- negation, cause, person --

    def _check_negation(self) -> None:
        def following(tokens: list[Token], position: int) -> set[str]:
            words = [t.value for t in tokens[position + 1 :] if t.kind == "word"
                     and t.value not in NEUTRAL | _VERBS | _NEGATIONS]
            return {f for w in words[:3] for f in _forms(w)}

        sources: list[tuple[set[int], set[str]]] = []
        for item in self.evidence:
            tokens = self.scanner.scan(item.text)
            sources += [(item.indices, following(tokens, j)) for j, t in enumerate(tokens) if t.value in _NEGATIONS]
        for i, token in enumerate(self.tokens):
            if token.kind != "word" or token.value not in _NEGATIONS:
                continue
            subject = self._subject(i)
            words = following(self.tokens, i)
            if not any(words & said and (subject is None or owners & subject) for owners, said in sources):
                self._fail("unsupported negation")

    def _check_relations(self) -> None:
        said = {t.value for t in self.tokens}
        for word in _CAUSAL & said:
            if not said & _COMPUTE:
                self._fail(f"unsupported cause: {word}")
        # "Metformin for diabetes": the reason for a drug or visit must be in that record.
        for left, right in zip(self.mentions, self.mentions[1:], strict=False):
            joining = {t.value for t in self.tokens[left.last + 1 : right.first]}
            kinds = {self.types[i] for i in left.indices}
            if "for" in joining and "and" not in joining and not left.indices & right.indices:
                if kinds & (_MED | _ENC | _PROC) and {self.types[i] for i in right.indices} <= _COND:
                    self._fail(f"the record does not link {left.label} to {right.label}")
        genders = {w for p in self.patient for w in ("female", "male") if w in p.words}
        if genders == {"female"} and said & {"he", "him", "his"} or genders == {"male"} and said & {"she", "her"}:
            self._fail("pronoun does not match the recorded gender")
