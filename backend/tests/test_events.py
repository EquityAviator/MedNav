"""Tests for canonical event schema and emitter (P1-8)."""

from __future__ import annotations

import pytest

from app.events.schema import EventEmitter, make_event


def test_make_event_validates_and_includes_required_fields():
    event = make_event(
        type="step_start",
        step="manifest",
        summary="Requesting manifest",
        backend="lm_studio",
        backend_model="medgemma-2-e4b-it",
        direction="model_to_fhir",
        data={"tool": "get_patient_data_manifest"},
    )
    assert event["event_id"]
    assert event["timestamp"]
    assert event["type"] == "step_start"
    assert event["step"] == "manifest"
    assert event["direction"] == "model_to_fhir"
    assert event["backend"] == "lm_studio"
    assert event["backend_model"] == "medgemma-2-e4b-it"
    assert event["summary"] == "Requesting manifest"
    assert event["data"]["tool"] == "get_patient_data_manifest"


def test_make_event_rejects_invalid_values():
    with pytest.raises(ValueError):
        make_event(type="bogus", step="manifest", summary="x", backend="lm_studio", backend_model="m")
    with pytest.raises(ValueError):
        make_event(type="step_start", step="bogus", summary="x", backend="lm_studio", backend_model="m")
    with pytest.raises(ValueError):
        make_event(
            type="flow", step="manifest", summary="x", backend="lm_studio", backend_model="m", direction="sideways"
        )
    with pytest.raises(ValueError):
        make_event(type="step_start", step="manifest", summary="x", backend="", backend_model="m")


@pytest.mark.asyncio
async def test_emitter_collects_and_forwards_to_async_sink():
    received = []

    async def sink(event):
        received.append(event)

    emitter = EventEmitter(backend="lm_studio", backend_model="medgemma-2-e4b-it", sink=sink)
    await emitter.emit(type="step_complete", step="manifest", summary="done")
    emitter.set_backend("ollama", "medgemma2:e4b")
    await emitter.emit(type="flow", step="retrieve_resource", summary="fetch", direction="fhir_to_model")

    assert len(emitter.events) == 2
    assert len(received) == 2
    assert received[0]["backend"] == "lm_studio"
    assert received[1]["backend"] == "ollama"
    assert received[1]["backend_model"] == "medgemma2:e4b"
    assert all("event_id" in e and "timestamp" in e for e in received)
