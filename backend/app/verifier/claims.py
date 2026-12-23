"""Deterministic claims verifier (FR-3.2, Architecture §4.2).

Final synthesis emits structured claims linked to ``fact_ids``. This module
resolves each id to a retrieved Fact; ``app.verifier.grounding`` then checks that
the claim says what those records say. Unsupported claims are stripped and
flagged; the user only sees the post-verifier answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.verifier.grounding import ClaimChecker

FACT_ID_PATTERN = re.compile(r"^fact-(\d+)$", re.IGNORECASE)
# Citation lists the model writes inline: "[fact-1]", "(calc-2)", "[fact-17, 18, calc-1]".
_ID_LIST = r"(?:fact|calc)-\d+(?:\s*,\s*(?:(?:fact|calc)-)?\d+)*"
_INLINE_FACT_MARKER_RE = re.compile(
    rf"\(\s*{_ID_LIST}\s*\)|\[\s*{_ID_LIST}\s*\]|\b(?:fact|calc)-\d+\b", re.IGNORECASE
)
_INLINE_LIST_RE = re.compile(rf"[\[(]\s*({_ID_LIST})\s*[\])]|\b((?:fact|calc)-\d+)\b", re.IGNORECASE)


def inline_fact_ids(text: str) -> list[str]:
    """Ids cited inline in claim text, expanding "[fact-17, 18]" to fact-17, fact-18."""
    ids: list[str] = []
    for listed, single in _INLINE_LIST_RE.findall(text or ""):
        kind = "fact"
        for token in re.split(r"\s*,\s*", listed or single):
            match = re.fullmatch(r"(?:(fact|calc)-)?(\d+)", token.strip(), re.IGNORECASE)
            if not match:
                continue
            kind = (match.group(1) or kind).lower()
            ident = f"{kind}-{match.group(2)}"
            if ident not in ids:
                ids.append(ident)
    return ids


def strip_inline_fact_markers(text: str) -> str:
    """Remove inline citation markers like ``(fact-1)`` or ``[fact-2]``.

    Models often append these to claim text. They are citation metadata, not
    clinical content, and their digits must not be treated as clinical numbers.
    """
    cleaned = _INLINE_FACT_MARKER_RE.sub("", text)
    cleaned = re.sub(r"\s+([.,;:])", r"\1", cleaned)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


@dataclass
class ClaimVerification:
    verified: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    pre_verifier_count: int = 0

    @property
    def post_verifier_count(self) -> int:
        return len(self.verified)


def fact_id_for_index(index: int) -> str:
    """Canonical 1-based fact id used in synthesis prompts."""
    return f"fact-{index + 1}"


def resolve_fact_id(fact_id: Any, fact_count: int) -> int | None:
    """Resolve ``fact-N`` (1-based) or a numeric string to a 0-based index."""
    if isinstance(fact_id, int):
        idx = fact_id - 1
        return idx if 0 <= idx < fact_count else None
    if not isinstance(fact_id, str):
        return None
    text = fact_id.strip()
    match = FACT_ID_PATTERN.match(text)
    if match:
        idx = int(match.group(1)) - 1
        return idx if 0 <= idx < fact_count else None
    if text.isdigit():
        idx = int(text) - 1
        return idx if 0 <= idx < fact_count else None
    return None


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().rstrip(".").lower()


def verify_claims(
    claims: Any,
    facts: list[dict[str, Any]],
    derived: list[dict[str, Any]] | None = None,
) -> ClaimVerification:
    """Verify model-emitted claims against retrieved Facts.

    ``derived`` are code-computed facts (``calc-N``: ages, series, counts). A claim
    citing one is checked against the derived sentence plus the record facts it was
    computed from, and keeps those record fact ids so it stays traceable.
    """
    result = ClaimVerification()
    if not isinstance(claims, list):
        return result

    facts = [f if isinstance(f, dict) else {} for f in facts]
    fact_texts = [str(f.get("fact", "")) for f in facts]
    index_by_source = {
        str(f.get("source_id")).lower(): i for i, f in enumerate(facts) if f.get("source_id")
    }
    derived_by_id = {
        str(d.get("id", "")).lower(): d for d in (derived or []) if isinstance(d, dict) and d.get("id")
    }
    for raw in claims:
        if not isinstance(raw, dict):
            continue
        result.pre_verifier_count += 1
        text = raw.get("text")
        text = strip_inline_fact_markers(text) if isinstance(text, str) else ""
        raw_ids = raw.get("fact_ids")
        fact_ids = raw_ids if isinstance(raw_ids, list) else []

        reasons: list[str] = []
        resolved_indices: list[int] = []
        derived_ids: list[str] = []
        derived_texts: list[str] = []
        derived_items: list[tuple[str, list[int]]] = []
        if not text:
            reasons.append("empty claim text")
        for fid in fact_ids:
            item = derived_by_id.get(fid.strip().lower()) if isinstance(fid, str) else None
            if item is not None:
                if item["id"] not in derived_ids:
                    derived_ids.append(item["id"])
                    derived_texts.append(str(item.get("text", "")))
                    underlying = [resolve_fact_id(u, len(fact_texts)) for u in item.get("fact_ids") or []]
                    derived_items.append((derived_texts[-1], [i for i in underlying if i is not None]))
                    resolved_indices.extend(i for i in underlying if i is not None and i not in resolved_indices)
                continue
            idx = resolve_fact_id(fid, len(fact_texts))
            if idx is None and isinstance(fid, str):
                # MedGemma sometimes cites the record id ("Observation/obs-1") instead of fact-N.
                idx = index_by_source.get(fid.strip().lower().rsplit("/", 1)[-1])
            if idx is not None and idx not in resolved_indices:
                resolved_indices.append(idx)
        # A claim may cite the two results of a trend but not the computed trend. The
        # computed fact is true of those records either way, so check against it too.
        # Record counts are left out: they name no single thing a claim could be about.
        cited = {fact_id_for_index(i) for i in resolved_indices}
        for item in derived_by_id.values():
            if item.get("kind") in ("series", "age") and item["id"] not in derived_ids and cited & set(item.get("fact_ids") or []):
                underlying = [resolve_fact_id(u, len(fact_texts)) for u in item["fact_ids"]]
                derived_items.append((str(item.get("text", "")), [i for i in underlying if i is not None]))
        resolved_ids = [fact_id_for_index(i) for i in resolved_indices]
        if not resolved_indices:
            reasons.append("no resolvable fact_ids")

        if text and resolved_indices:
            quoted = {_plain(t) for t in (*derived_texts, *(fact_texts[i] for i in resolved_indices))}
            if _plain(text) not in quoted:  # repeating a cited fact word for word is always supported
                checker = ClaimChecker(facts, resolved_indices, derived_items)
                reasons.extend(checker.check(text))

        entry = {"text": text, "fact_ids": resolved_ids or fact_ids}
        if reasons:
            entry["reasons"] = reasons
            result.rejected.append(entry)
        else:
            verified: dict[str, Any] = {"text": text, "fact_ids": resolved_ids}
            if derived_ids:
                verified["derived_ids"] = derived_ids
            result.verified.append(verified)
    return result


def format_verified_answer(
    verified_claims: list[dict[str, Any]],
    *,
    truncation_notes: list[str] | None = None,
) -> str:
    """Render the user-visible answer from verified claims only."""
    parts = [str(c.get("text", "")).strip() for c in verified_claims if str(c.get("text", "")).strip()]
    answer = "\n\n".join(parts)
    notes = [n.strip() for n in (truncation_notes or []) if isinstance(n, str) and n.strip()]
    if notes:
        unique_notes = list(dict.fromkeys(notes))
        note_block = " ".join(unique_notes)
        answer = f"{answer}\n\nNote: {note_block}" if answer else f"Note: {note_block}"
    return answer


def format_raw_facts(facts: list[dict[str, Any]]) -> str:
    """Raw fact list returned when synthesis is unavailable."""
    lines: list[str] = []
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        text = str(fact.get("fact", "")).strip()
        source_type = fact.get("source_type", "Resource")
        source_id = fact.get("source_id", "?")
        if text:
            lines.append(f"- {text} ({source_type}/{source_id})")
    return "\n".join(lines)
