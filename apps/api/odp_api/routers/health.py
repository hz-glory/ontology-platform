"""Liveness, readiness, and version endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import PlainTextResponse

from odp_core.settings import get_settings
from odp_db.session import check_database

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.service_name,
        "version": settings.version,
        "environment": settings.app_env,
    }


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


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> PlainTextResponse:
    metrics = getattr(request.app.state, "metrics", None)
    body = metrics.prometheus() if metrics is not None else "# ODP Core metrics unavailable\n"
    return PlainTextResponse(body, media_type="text/plain; version=0.0.4")


@router.get("/api/v1/metrics", include_in_schema=False)
def metrics_v1(request: Request) -> PlainTextResponse:
    return metrics(request)


@router.get("/version")
def version() -> dict[str, str]:
    settings = get_settings()
    return {
        "service": settings.service_name,
        "version": settings.version,
        "environment": settings.app_env,
    }
