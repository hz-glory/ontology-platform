"""Entity resolution endpoints (R4-4b)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from odp_api.dependencies import EntityResolutionServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["entity-resolution"],
    responses=ERROR_RESPONSES,
)


class MergeRequest(BaseModel):
    survivor: str | None = None
    duplicates: list[str]


@router.get("/projects/{project_id}/entity-resolution")
def list_rules(
    project_id: UUID,
    principal: PrincipalDep,
    service: EntityResolutionServiceDep,
) -> dict[str, Any]:
    return {"items": service.list_rules(project_id, principal)}


@router.get("/projects/{project_id}/entity-resolution/{name}/duplicates")
def find_duplicates(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: EntityResolutionServiceDep,
) -> dict[str, Any]:
    return service.find_duplicates(project_id, name, principal)


@router.post("/projects/{project_id}/entity-resolution/{name}/merge")
def merge_entities(
    project_id: UUID,
    name: str,
    body: MergeRequest,
    principal: PrincipalDep,
    service: EntityResolutionServiceDep,
) -> dict[str, Any]:
    return service.merge(project_id, name, body.survivor, body.duplicates, principal)


@router.post("/projects/{project_id}/entity-resolution/{name}/auto-merge")
def auto_merge_entities(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: EntityResolutionServiceDep,
) -> dict[str, Any]:
    return service.auto_merge(project_id, name, principal)
