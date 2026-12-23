"""SQLite LLM response cache (P4-5).

Opt-in local cache keyed by model + normalized request payload. Stores raw
OpenAI-compatible JSON responses; no patient data is sent anywhere.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_CACHE_PATH = Path(__file__).resolve().parents[3] / "data" / "llm_cache.sqlite"


def _cache_key(model: str, payload: dict[str, Any]) -> str:
    material = json.dumps({"model": model, "payload": payload}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class SQLiteLLMCache:
    """Small, thread-safe SQLite cache for raw LLM responses."""

    def __init__(self, db_path: str | Path | None = None, *, ttl_seconds: int = 86400) -> None:
        configured = db_path or os.getenv("LLM_CACHE_PATH") or str(DEFAULT_CACHE_PATH)
        path = Path(configured)
        if not path.is_absolute():
            path = Path(__file__).resolve().parents[3] / path
        self.db_path = path
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_cache (
                  cache_key TEXT PRIMARY KEY,
                  model TEXT NOT NULL,
                  created_at REAL NOT NULL,
                  response TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def get(self, model: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        key = _cache_key(model, payload)
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT created_at, response FROM llm_cache WHERE cache_key = ?", (key,)
            ).fetchone()
        if row is None:
            return None
        if self.ttl_seconds >= 0 and now - float(row["created_at"]) > self.ttl_seconds:
            return None
        try:
            data = json.loads(row["response"])
        except (ValueError, TypeError):
            return None
        return data if isinstance(data, dict) else None

    def set(self, model: str, payload: dict[str, Any], response: dict[str, Any]) -> None:
        key = _cache_key(model, payload)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_cache (cache_key, model, created_at, response)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                  created_at = excluded.created_at,
                  response = excluded.response
                """,
                (key, model, time.time(), json.dumps(response, separators=(",", ":"))),
            )
            conn.commit()

    def clear(self) -> int:
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM llm_cache")
            conn.commit()
            return cursor.rowcount
