"""Local PostgreSQL run-history store (Priority 2 replacement for Supabase).

- Loopback-only by default (consistent with MedNav privacy policy).
- Stores completed/failed agent runs (steps, events, full result) so recent
  queries survive reloads per patient.
- Schema is created from ``backend/migrations/001_create_mednav_runs.sql``
  (idempotent). The store is optional: if PostgreSQL is unavailable the API
  returns 503 and the UI simply has no history.
"""

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DEFAULT_DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/mednav"
MIGRATION_PATH = Path(__file__).resolve().parents[2] / "migrations" / "001_create_mednav_runs.sql"

_SELECT_COLUMNS = """
  run_id, patient_id, query, mode, status, answer_state, steps, events,
  result, error, started_at, completed_at, total_latency_ms, backend,
  backend_model, created_at
"""


class RunStoreError(Exception):
    """Raised when the run-history database is unreachable or invalid."""


def _env_allow_external() -> bool:
    return os.getenv("ALLOW_EXTERNAL_ENDPOINTS", "").strip().lower() in {"1", "true", "yes", "on"}


def validate_database_url(url: str, *, allow_external: bool = False) -> None:
    """Ensure the database URL is PostgreSQL and loopback unless explicitly allowed."""
    if not isinstance(url, str) or not url.strip():
        raise RunStoreError("DATABASE_URL is empty")
    parsed = urlparse(url)
    if parsed.scheme not in ("postgresql", "postgres"):
        raise RunStoreError(f"DATABASE_URL must be a PostgreSQL URL, got scheme {parsed.scheme!r}")
    host = (parsed.hostname or "").strip().lower()
    if host not in ("localhost", "127.0.0.1", "::1") and not allow_external:
        raise RunStoreError(
            "Blocked non-loopback PostgreSQL host. Enable 'Allow external endpoints' "
            "if this is intentional."
        )


def _to_datetime(value: Any, *, field: str, required: bool = False) -> datetime | None:
    if value is None or value == "":
        if required:
            raise RunStoreError(f"{field} is required")
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError as exc:
            raise RunStoreError(f"Invalid {field}: {value!r}") from exc
    raise RunStoreError(f"Invalid {field}: {value!r}")


def _iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()
    return None


def _row_to_run(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["run_id"],
        "run_id": row["run_id"],
        "patient_id": row["patient_id"],
        "query": row["query"],
        "mode": row.get("mode"),
        "status": row["status"],
        "answer_state": row.get("answer_state"),
        "steps": row.get("steps") or [],
        "events": row.get("events") or [],
        "result": row.get("result"),
        "error": row.get("error"),
        "started_at": _iso(row.get("started_at")),
        "completed_at": _iso(row.get("completed_at")),
        "total_latency_ms": row.get("total_latency_ms"),
        "backend": row.get("backend"),
        "backend_model": row.get("backend_model"),
        "created_at": _iso(row.get("created_at")),
    }


class RunStore:
    """Synchronous psycopg-backed store; call from async routes via to_thread."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        allow_external: bool | None = None,
    ) -> None:
        self.database_url = (database_url or os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL).strip()
        self.allow_external = _env_allow_external() if allow_external is None else allow_external
        self._initialized = False
        self._lock = threading.Lock()

    def _connect(self) -> psycopg.Connection:
        validate_database_url(self.database_url, allow_external=self.allow_external)
        try:
            return psycopg.connect(
                self.database_url,
                connect_timeout=3,
                row_factory=dict_row,
            )
        except psycopg.Error as exc:
            raise RunStoreError(f"PostgreSQL unreachable: {exc}") from exc

    def ensure_schema(self) -> None:
        if self._initialized:
            return
        with self._lock:
            if self._initialized:
                return
            sql = MIGRATION_PATH.read_text(encoding="utf-8")
            try:
                with self._connect() as conn:
                    with conn.cursor() as cur:
                        cur.execute(sql)
                    conn.commit()
            except psycopg.Error as exc:
                raise RunStoreError(f"Could not initialize run schema: {exc}") from exc
            self._initialized = True

    def ping(self) -> bool:
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
            return True
        except RunStoreError:
            return False

    def save_run(self, run: dict[str, Any]) -> dict[str, Any]:
        self.ensure_schema()
        run_id = str(run.get("run_id") or "").strip()
        patient_id = str(run.get("patient_id") or "").strip()
        query = str(run.get("query") or "").strip()
        status = str(run.get("status") or "complete").strip()
        if not run_id or not patient_id or not query:
            raise RunStoreError("run_id, patient_id and query are required")
        started_at = _to_datetime(run.get("started_at"), field="started_at", required=True)
        completed_at = _to_datetime(run.get("completed_at"), field="completed_at")
        result = run.get("result")
        steps = run.get("steps") or []
        events = run.get("events") or []
        if not isinstance(steps, list) or not isinstance(events, list):
            raise RunStoreError("steps and events must be lists")
        if result is not None and not isinstance(result, dict):
            raise RunStoreError("result must be an object or null")

        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO mednav_runs (
                          run_id, patient_id, query, mode, status, answer_state,
                          steps, events, result, error, started_at, completed_at,
                          total_latency_ms, backend, backend_model
                        ) VALUES (
                          %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        ON CONFLICT (run_id) DO NOTHING
                        """,
                        (
                            run_id,
                            patient_id,
                            query,
                            run.get("mode"),
                            status,
                            run.get("answer_state"),
                            Jsonb(steps),
                            Jsonb(events),
                            Jsonb(result) if result is not None else None,
                            run.get("error"),
                            started_at,
                            completed_at,
                            run.get("total_latency_ms"),
                            run.get("backend"),
                            run.get("backend_model"),
                        ),
                    )
                    cur.execute(
                        f"SELECT {_SELECT_COLUMNS} FROM mednav_runs WHERE run_id = %s",
                        (run_id,),
                    )
                    row = cur.fetchone()
                conn.commit()
        except psycopg.Error as exc:
            raise RunStoreError(f"Could not save run: {exc}") from exc
        if row is None:
            raise RunStoreError("Run was not persisted")
        return _row_to_run(row)

    def list_runs(self, patient_id: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        self.ensure_schema()
        if limit <= 0:
            raise RunStoreError("limit must be positive")
        try:
            with self._connect() as conn, conn.cursor() as cur:
                if patient_id:
                    cur.execute(
                        f"""
                            SELECT {_SELECT_COLUMNS} FROM mednav_runs
                            WHERE patient_id = %s
                            ORDER BY started_at DESC
                            LIMIT %s
                            """,
                        (patient_id, limit),
                    )
                else:
                    cur.execute(
                        f"""
                            SELECT {_SELECT_COLUMNS} FROM mednav_runs
                            ORDER BY started_at DESC
                            LIMIT %s
                            """,
                        (limit,),
                    )
                rows = cur.fetchall()
        except psycopg.Error as exc:
            raise RunStoreError(f"Could not list runs: {exc}") from exc
        return [_row_to_run(row) for row in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        self.ensure_schema()
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    f"SELECT {_SELECT_COLUMNS} FROM mednav_runs WHERE run_id = %s",
                    (run_id,),
                )
                row = cur.fetchone()
        except psycopg.Error as exc:
            raise RunStoreError(f"Could not load run: {exc}") from exc
        return _row_to_run(row) if row is not None else None
