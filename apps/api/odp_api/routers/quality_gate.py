"""Quality quarantine review endpoints (N4)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from odp_api.dependencies import PrincipalDep, QualityGateServiceDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["quality-gate"],
    responses=ERROR_RESPONSES,
)


class QuarantineDecisionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2048)


@router.get("/projects/{project_id}/quality/quarantine")
def list_quarantine(
    project_id: UUID,
    principal: PrincipalDep,
    service: QualityGateServiceDep,
    status: Annotated[
        str | None,
        Query(pattern="^(pending|resolved|discarded)$"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict[str, Any]:
    return {
        "items": service.list_quarantine(project_id, principal, status=status, limit=limit)
    }


@router.get("/projects/{project_id}/quality/quarantine/{quarantine_id}")
def get_quarantine(
    project_id: UUID,
    quarantine_id: UUID,
    principal: PrincipalDep,
    service: QualityGateServiceDep,
) -> dict[str, Any]:
    return service.get_quarantine(project_id, quarantine_id, principal)


@router.post("/projects/{project_id}/quality/quarantine/{quarantine_id}/retry")
def retry_quarantine(
    project_id: UUID,
    quarantine_id: UUID,
    principal: PrincipalDep,
    service: QualityGateServiceDep,
    body: QuarantineDecisionRequest | None = None,
) -> dict[str, Any]:
    return service.retry(
        project_id,
        quarantine_id,
        principal,
        note=body.note if body else None,
    )


@router.post("/projects/{project_id}/quality/quarantine/{quarantine_id}/discard")
def discard_quarantine(
    project_id: UUID,
    quarantine_id: UUID,
    principal: PrincipalDep,
    service: QualityGateServiceDep,
    body: QuarantineDecisionRequest | None = None,
) -> dict[str, Any]:
    return service.discard(
        project_id,
        quarantine_id,
        principal,
        note=body.note if body else None,
    )
