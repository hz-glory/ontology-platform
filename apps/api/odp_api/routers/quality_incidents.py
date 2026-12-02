"""Manufacturing quality incident investigation endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import PrincipalDep, QualityIncidentServiceDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["quality-incidents"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/quality-incidents")
def list_incidents(
    project_id: UUID,
    principal: PrincipalDep,
    service: QualityIncidentServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return {"items": service.list_incidents(project_id, principal, limit=limit)}


@router.get("/projects/{project_id}/quality-incidents/investigate")
def investigate(
    project_id: UUID,
    principal: PrincipalDep,
    service: QualityIncidentServiceDep,
    inspection: Annotated[
        str, Query(description="QualityInspection primary key, e.g. QI-00001")
    ],
) -> dict[str, Any]:
    return service.investigate(project_id, inspection, principal)
