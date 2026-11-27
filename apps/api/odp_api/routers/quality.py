"""Data-quality assessment endpoints (R4-4a)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import PrincipalDep, QualityServiceDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["quality"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/quality")
def assess_quality(
    project_id: UUID,
    principal: PrincipalDep,
    service: QualityServiceDep,
    limit: Annotated[int, Query(ge=1, le=50_000)] = 10_000,
) -> dict[str, Any]:
    return service.assess(project_id, principal, limit=limit)
