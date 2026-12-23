"""Tests for context ceiling enforcement (Architecture §4.2, SDLC §4.2)."""

from __future__ import annotations

from app.tools.context_budget import (
    enforce_context_ceiling,
    estimate_tokens,
    strip_bulky_fields,
)


def _obs(index: int, note: str = "") -> dict:
    return {
        "resourceType": "Observation",
        "id": f"obs-{index}",
        "meta": {"versionId": "1", "lastUpdated": "2026-01-01T00:00:00Z"},
        "text": {"status": "generated", "div": "<div>" + ("x" * 500) + "</div>"},
        "extension": [{"url": "http://example.org/ext", "valueString": "bulky" * 100}],
        "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4"}], "text": "Hemoglobin A1c"},
        "valueQuantity": {"value": 7.1 + index, "unit": "%"},
        "note": [{"text": note or "a" * 200}],
    }


def test_strip_bulky_fields_removes_meta_root_text_and_extensions_only():
    resource = _obs(1)
    resource["component"] = [
        {"code": {"text": "keep me"}, "extension": [{"url": "x"}]}
    ]
    cleaned = strip_bulky_fields(resource)
    assert "meta" not in cleaned
    assert "text" not in cleaned
    assert "extension" not in cleaned
    assert cleaned["code"]["text"] == "Hemoglobin A1c"  # nested concept text kept
    assert cleaned["component"][0]["code"]["text"] == "keep me"
    assert "extension" not in cleaned["component"][0]
    # original not mutated
    assert "meta" in resource


def test_estimate_tokens_is_deterministic():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
    assert estimate_tokens({"a": 1}) == estimate_tokens({"a": 1})


def test_trim_keeps_most_recent_until_under_ceiling():
    resources = [_obs(i) for i in range(30)]  # index 0 newest
    budgeted = enforce_context_ceiling(resources, total_available=143, max_tokens=3000)
    assert budgeted.estimated_tokens <= 3000
    assert budgeted.truncated is True
    assert budgeted.total_available == 143
    assert 0 < budgeted.shown_count < 30
    assert budgeted.resources[0]["id"] == "obs-0"  # newest kept
    assert budgeted.resources[-1]["id"] == f"obs-{budgeted.shown_count - 1}"
    assert budgeted.dropped_for_budget == 30 - budgeted.shown_count


def test_not_truncated_when_all_fit():
    resources = [_obs(0), _obs(1)]
    budgeted = enforce_context_ceiling(resources, total_available=2, max_tokens=3000)
    assert budgeted.truncated is False
    assert budgeted.shown_count == 2
    assert budgeted.estimated_tokens <= 3000


def test_total_larger_than_fetched_marks_truncated():
    resources = [_obs(0), _obs(1)]
    budgeted = enforce_context_ceiling(resources, total_available=20, max_tokens=3000)
    assert budgeted.truncated is True
    assert budgeted.shown_count == 2
    assert budgeted.total_available == 20


def test_oversized_single_resource_is_dropped_to_respect_ceiling():
    huge = _obs(0, note="z" * 20000)
    budgeted = enforce_context_ceiling([huge], total_available=1, max_tokens=3000)
    assert budgeted.estimated_tokens <= 3000
    assert budgeted.shown_count == 0
    assert budgeted.truncated is True
