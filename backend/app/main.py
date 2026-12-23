"""MedNav FastAPI backend entrypoint.

Fixed loopback binding: 127.0.0.1:8000. CORS is locked to the frontend origin.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import config as config_routes
from app.api.routes import health as health_routes
from app.api.routes import patients as patients_routes
from app.api.routes import query as query_routes
from app.api.routes import runs as runs_routes
from app.config.defaults import BACKEND_HOST, BACKEND_PORT, FRONTEND_ORIGIN
from app.config.service import SettingsService
from app.db.run_store import RunStore


def create_app(
    settings_service: SettingsService | None = None,
    run_store: RunStore | None = None,
) -> FastAPI:
    """Application factory (tests inject a SettingsService and/or RunStore)."""
    application = FastAPI(title="MedNav API", version="1.0.0")
    application.state.settings_service = settings_service or SettingsService()
    application.state.run_store = run_store or RunStore()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[FRONTEND_ORIGIN],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(health_routes.router)
    application.include_router(config_routes.router)
    application.include_router(patients_routes.router)
    application.include_router(query_routes.router)
    application.include_router(runs_routes.router)
    return application


app = create_app()


def run() -> None:
    """Start the backend on the fixed loopback port (127.0.0.1:8000)."""
    import uvicorn

    uvicorn.run("app.main:app", host=BACKEND_HOST, port=BACKEND_PORT, reload=False)


if __name__ == "__main__":
    run()
