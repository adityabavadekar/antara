"""App factory: routers, middleware, lifespan model load, /metrics.

Only /health exists so far. It is enough to prove the container serves, wire the frontend
against a real origin, and give CI something to smoke-test before any model is trained.
"""

from __future__ import annotations

from fastapi import FastAPI

from antara import __version__
from antara.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Antara",
        version=__version__,
        summary="Temporal densification of geostationary thermal-infrared imagery",
    )

    @app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "model_loaded": False,
            "model_alias": settings.model_alias,
        }

    return app


app = create_app()
