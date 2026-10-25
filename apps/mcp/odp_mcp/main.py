"""MCP service shell.

M0 exposes health and a deliberately unimplemented /mcp endpoint. The real MCP
runtime (tool discovery and typed action tools) lands in M6.
"""

from __future__ import annotations

import logging

import uvicorn
from fastapi import APIRouter, FastAPI, Response, status
from fastapi.responses import JSONResponse

from odp_core.logging import configure_logging
from odp_core.settings import get_settings
from odp_db.session import check_database
from odp_mcp.middleware import RequestIdMiddleware

logger = logging.getLogger(__name__)
router = APIRouter(tags=["mcp"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    settings = get_settings()
    return {"status": "ok", "service": settings.service_name, "version": settings.version}


@router.get("/readyz")
def readyz(response: Response) -> dict[str, object]:
    try:
        check_database()
    except Exception:
        logger.exception("readiness.database_unavailable")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "error",
            "service": get_settings().service_name,
            "checks": {"database": "error"},
        }
    return {
        "status": "ok",
        "service": get_settings().service_name,
        "checks": {"database": "ok"},
    }


@router.post("/mcp")
def mcp_endpoint() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        content={
            "error": {
                "code": "MCP_NOT_IMPLEMENTED",
                "message": "MCP runtime is planned for M6.",
            }
        },
    )


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.service_name, settings.log_level)

    app = FastAPI(
        title="ODP Core MCP",
        version=settings.version,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
    )
    app.add_middleware(RequestIdMiddleware)
    app.include_router(router)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "service": settings.service_name,
            "version": settings.version,
            "health": "/healthz",
            "ready": "/readyz",
            "mcp": "/mcp",
        }

    return app


app = create_app()


def run() -> None:
    settings = get_settings()
    uvicorn.run(
        "odp_mcp.main:app",
        host="0.0.0.0",
        port=8001,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    run()
