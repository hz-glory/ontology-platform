"""Publish-time blast-radius endpoint (R4-1)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import ImpactServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["impact"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/ontology/impact")
def analyze_impact(
    project_id: UUID,
    principal: PrincipalDep,
    service: ImpactServiceDep,
) -> dict[str, Any]:
    return service.analyze(project_id, principal)
