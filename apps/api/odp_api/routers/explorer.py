"""Config-generated object explorer panels (FDE views)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import ObjectExplorerServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["object-explorer"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/explorer/panels")
def list_panels(
    project_id: UUID,
    principal: PrincipalDep,
    service: ObjectExplorerServiceDep,
) -> dict[str, Any]:
    return {"items": service.list_panels(project_id, principal)}


@router.get("/projects/{project_id}/explorer/charts/{name}")
def chart(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: ObjectExplorerServiceDep,
) -> dict[str, Any]:
    return service.chart(project_id, name, principal)


@router.get("/projects/{project_id}/explorer/compare/{name}")
def compare(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: ObjectExplorerServiceDep,
) -> dict[str, Any]:
    return service.compare(project_id, name, principal)


@router.get("/projects/{project_id}/explorer/pivots/{name}")
def pivot(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: ObjectExplorerServiceDep,
) -> dict[str, Any]:
    return service.pivot(project_id, name, principal)
