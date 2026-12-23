"""Tests for local PostgreSQL run history (API + store)."""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.config.service import SettingsService
from app.db.run_store import RunStore, RunStoreError, validate_database_url
from app.main import create_app


class FakeStore:
    def __init__(self, *, fail: bool = False):
        self.runs: list[dict] = []
        self.fail = fail

    def save_run(self, run: dict) -> dict:
        if self.fail:
            raise RunStoreError("db down")
        record = {
            "id": run["run_id"],
            "run_id": run["run_id"],
            "patient_id": run["patient_id"],
            "query": run["query"],
            "mode": run.get("mode"),
            "status": run["status"],
            "answer_state": run.get("answer_state"),
            "steps": run.get("steps", []),
            "events": run.get("events", []),
            "result": run.get("result"),
            "error": run.get("error"),
            "started_at": str(run["started_at"]),
            "completed_at": str(run["completed_at"]) if run.get("completed_at") else None,
            "total_latency_ms": run.get("total_latency_ms"),
            "backend": run.get("backend"),
            "backend_model": run.get("backend_model"),
        }
        existing = next((r for r in self.runs if r["run_id"] == record["run_id"]), None)
        if existing:
            return existing
        self.runs.insert(0, record)
        return record

    def list_runs(self, patient_id: str | None = None, limit: int = 10) -> list[dict]:
        if self.fail:
            raise RunStoreError("db down")
        runs = [r for r in self.runs if not patient_id or r["patient_id"] == patient_id]
        return runs[:limit]

    def get_run(self, run_id: str) -> dict | None:
        if self.fail:
            raise RunStoreError("db down")
        return next((r for r in self.runs if r["run_id"] == run_id), None)


def _payload(run_id: str = "run-abc123") -> dict:
    return {
        "run_id": run_id,
        "patient_id": "pat-001",
        "query": "What was the latest HbA1c?",
        "mode": "clinical",
        "status": "complete",
        "answer_state": "grounded",
        "steps": [{"id": "step-0", "kind": "manifest", "status": "done", "label": "Patient manifest", "detail": "ok"}],
        "events": [{"type": "final", "summary": "done"}],
        "result": {
            "answer_state": "grounded",
            "final_answer": "The latest HbA1c was 7.1%.",
            "claims": [{"text": "The latest HbA1c was 7.1%.", "fact_ids": ["fact-1"]}],
            "sources": [{"resource_type": "Observation", "resource_id": "obs-1"}],
        },
        "started_at": "2026-12-16T00:00:00+05:00",
        "completed_at": "2026-12-16T00:00:03+05:00",
        "total_latency_ms": 3000,
        "backend": "lm_studio",
        "backend_model": "medgemma-2-e4b-it",
    }


def _app(tmp_path, store):
    return create_app(SettingsService(path=tmp_path / "settings.json"), run_store=store)


async def _client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def test_validate_database_url():
    validate_database_url("postgresql://postgres@127.0.0.1:5432/mednav")
    validate_database_url("postgresql://postgres@localhost:5432/mednav")
    with pytest.raises(RunStoreError):
        validate_database_url("postgresql://user:pw@db.example.com:5432/mednav")
    with pytest.raises(RunStoreError):
        validate_database_url("sqlite:///tmp/x.db")
    validate_database_url("postgresql://user:pw@db.example.com:5432/mednav", allow_external=True)


@pytest.mark.asyncio
async def test_runs_api_save_list_get(tmp_path):
    store = FakeStore()
    app = _app(tmp_path, store)
    async with await _client(app) as client:
        saved = await client.post("/api/runs", json=_payload())
        assert saved.status_code == 200
        body = saved.json()
        assert body["run_id"] == "run-abc123"
        assert body["result"]["final_answer"].startswith("The latest HbA1c")

        listed = await client.get("/api/runs?patient_id=pat-001&limit=5")
        assert listed.status_code == 200
        runs = listed.json()["runs"]
        assert len(runs) == 1
        assert runs[0]["query"] == "What was the latest HbA1c?"

        single = await client.get("/api/runs/run-abc123")
        assert single.status_code == 200
        assert single.json()["backend"] == "lm_studio"

        missing = await client.get("/api/runs/nope")
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_runs_api_returns_503_when_db_unavailable(tmp_path):
    app = _app(tmp_path, FakeStore(fail=True))
    async with await _client(app) as client:
        saved = await client.post("/api/runs", json=_payload())
        assert saved.status_code == 503
        listed = await client.get("/api/runs")
        assert listed.status_code == 503


def _pg_available() -> bool:
    return RunStore().ping()


PG_AVAILABLE = _pg_available()


@pytest.mark.skipif(not PG_AVAILABLE, reason="local PostgreSQL not available")
def test_run_store_live_postgres_roundtrip():
    store = RunStore()
    run_id = f"test-run-{uuid.uuid4().hex[:12]}"
    payload = _payload(run_id)
    payload["started_at"] = "2026-12-16T00:00:00+05:00"
    payload["completed_at"] = "2026-12-16T00:00:03+05:00"
    saved = store.save_run(payload)
    assert saved["run_id"] == run_id
    assert saved["result"]["answer_state"] == "grounded"
    assert saved["steps"][0]["kind"] == "manifest"

    # idempotent re-save
    again = store.save_run(payload)
    assert again["run_id"] == run_id

    runs = store.list_runs("pat-001", limit=50)
    assert any(r["run_id"] == run_id for r in runs)

    loaded = store.get_run(run_id)
    assert loaded is not None
    assert loaded["query"] == payload["query"]
    assert loaded["events"][0]["type"] == "final"
    assert store.get_run("does-not-exist") is None

    # cleanup test row
    import psycopg

    with psycopg.connect(store.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM mednav_runs WHERE run_id = %s", (run_id,))
        conn.commit()
