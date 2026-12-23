"""FastAPI route modules (health/config, patients, query/SSE, runs)."""

from app.api.routes import config, health, patients, query, runs

__all__ = ["config", "health", "patients", "query", "runs"]
