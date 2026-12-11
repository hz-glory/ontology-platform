"""Liveness, readiness, and version endpoints."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from odp_api.dependencies import get_session
from odp_core.settings import get_settings
from odp_db.models import (
    ActionApproval,
    ActionExecution,
    JobQueue,
    ObjectEmbedding,
    ObjectRecord,
    OutboxEvent,
)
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


@router.get("/metrics/ops", include_in_schema=False)
def ops_metrics(
    session: Annotated[Session, Depends(get_session)],
) -> PlainTextResponse:
    """Operational gauges for alerting (not part of the public OpenAPI)."""

    def count(statement) -> int:
        return int(session.scalar(statement) or 0)

    outbox_dead = count(
        select(func.count()).select_from(OutboxEvent).where(OutboxEvent.status == "dead")
    )
    outbox_pending = count(
        select(func.count()).select_from(OutboxEvent).where(OutboxEvent.status == "pending")
    )
    approvals_pending = count(
        select(func.count()).select_from(ActionApproval).where(ActionApproval.status == "pending")
    )
    actions_failed = count(
        select(func.count())
        .select_from(ActionExecution)
        .where(ActionExecution.status == "failed")
    )
    objects = count(
        select(func.count()).select_from(ObjectRecord).where(ObjectRecord.deleted_at.is_(None))
    )
    indexed = count(select(func.count()).select_from(ObjectEmbedding))
    last_job = session.scalar(select(func.max(JobQueue.completed_at)))
    lines = [
        "# HELP odp_outbox_dead_total Dead-lettered outbox events.",
        "# TYPE odp_outbox_dead_total gauge",
        f"odp_outbox_dead_total {outbox_dead}",
        "# HELP odp_outbox_pending Pending outbox events.",
        "# TYPE odp_outbox_pending gauge",
        f"odp_outbox_pending {outbox_pending}",
        "# HELP odp_approvals_pending Pending approval decisions.",
        "# TYPE odp_approvals_pending gauge",
        f"odp_approvals_pending {approvals_pending}",
        "# HELP odp_action_executions_failed_total Failed action executions.",
        "# TYPE odp_action_executions_failed_total gauge",
        f"odp_action_executions_failed_total {actions_failed}",
        "# HELP odp_objects_total Active object records.",
        "# TYPE odp_objects_total gauge",
        f"odp_objects_total {objects}",
        "# HELP odp_semantic_index_objects Indexed object embeddings.",
        "# TYPE odp_semantic_index_objects gauge",
        f"odp_semantic_index_objects {indexed}",
        "# HELP odp_worker_last_job_timestamp Unix timestamp of the last completed job.",
        "# TYPE odp_worker_last_job_timestamp gauge",
        f"odp_worker_last_job_timestamp {int(last_job.timestamp()) if last_job else 0}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@router.get("/version")
def version() -> dict[str, str]:
    settings = get_settings()
    return {
        "service": settings.service_name,
        "version": settings.version,
        "environment": settings.app_env,
    }
