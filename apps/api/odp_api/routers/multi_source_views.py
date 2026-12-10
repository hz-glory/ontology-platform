"""Read-only multi-source ontology views (R4 trust & scale)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import MultiSourceViewServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["multi-source-views"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/multi-source-views")
def list_views(
    project_id: UUID,
    principal: PrincipalDep,
    service: MultiSourceViewServiceDep,
) -> dict[str, Any]:
    return {"items": service.list_views(project_id, principal)}


@router.get("/projects/{project_id}/multi-source-views/{name}/records")
def view_records(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: MultiSourceViewServiceDep,
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    return service.records(project_id, name, principal, limit=limit)


@router.post("/projects/{project_id}/multi-source-views/{name}/write-back")
def write_back(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: MultiSourceViewServiceDep,
) -> dict[str, Any]:
    return service.write_back(project_id, name, principal)
