"""FastAPI application factory."""
from __future__ import annotations

from fastapi import FastAPI

from .api import admin_router, router


def create_app() -> FastAPI:
    app = FastAPI(
        title="Membership space - mini program subscriptions",
        version="1.0.0",
    )
    app.include_router(router)
    app.include_router(admin_router)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    return app


app = create_app()

