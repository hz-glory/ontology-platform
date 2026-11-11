"""FastAPI application entry point."""

from __future__ import annotations

import logging

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from odp_api.errors import register_exception_handlers
from odp_api.middleware.request_id import RequestIdMiddleware
from odp_api.routers import (
    actions,
    agent,
    auth,
    dev,
    executions,
    groups,
    health,
    imports,
    integrations,
    kpis,
    mcp,
    object_sets,
    objects,
    ontology,
    outbox,
    projects,
    queries,
    semantic,
    tenants,
)
from odp_core.logging import configure_logging
from odp_core.settings import get_settings

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.service_name, settings.log_level)
    if settings.auth_mode == "dev":
        logger.warning("auth.development_mode_enabled: all requests resolve to a development owner")

    app = FastAPI(
        title="ODP Core API",
        summary="Ontology Delivery Platform API",
        version=settings.version,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
    )

    register_exception_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id", "ETag", "Content-Disposition"],
    )

    app.include_router(health.router)
    app.include_router(ontology.router)
    app.include_router(objects.router)
    app.include_router(object_sets.router)
    app.include_router(kpis.router)
    app.include_router(actions.router)
    app.include_router(executions.router)
    app.include_router(groups.router)
    app.include_router(imports.router)
    app.include_router(integrations.router)
    app.include_router(outbox.router)
    app.include_router(queries.router)
    app.include_router(semantic.router)
    app.include_router(mcp.router)
    app.include_router(agent.router)
    app.include_router(auth.router)
    app.include_router(tenants.router)
    app.include_router(projects.router)
    app.include_router(dev.router)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "service": settings.service_name,
            "version": settings.version,
            "docs": "/docs" if not settings.is_production else "disabled",
            "health": "/healthz",
            "ready": "/readyz",
        }

    return app


app = create_app()


def run() -> None:
    settings = get_settings()
    uvicorn.run(
        "odp_api.main:app",
        host="0.0.0.0",
        port=8000,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    run()
