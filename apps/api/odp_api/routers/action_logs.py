"""Action execution log exposed as a read-only ontology object (D2)."""

from __future__ import annotations

import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from odp_api.dependencies import ActionLogObjectServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_db.object_service import ObjectFilter, ObjectSort

router = APIRouter(
    prefix="/api/v1",
    tags=["action-logs"],
    responses=ERROR_RESPONSES,
)


class AggregateRequest(BaseModel):
    groupBy: list[str] = Field(min_length=1, max_length=2)
    function: str = "count"
    property: str | None = None
    filters: str | None = None
    limit: int = Field(default=20, ge=1, le=100)


def _filters(raw: str | None) -> list[ObjectFilter]:
    if not raw:
        return []
    data = json.loads(raw)
    return [ObjectFilter(item["property"], item["operator"], str(item["value"])) for item in data]


def _sorts(raw: str | None) -> list[ObjectSort]:
    if not raw:
        return []
    data = json.loads(raw)
    return [ObjectSort(item["property"], item.get("direction", "asc")) for item in data]


@router.get("/projects/{project_id}/action-logs/contract")
def contract(
    project_id: UUID,
    principal: PrincipalDep,
    service: ActionLogObjectServiceDep,
) -> dict[str, Any]:
    return service.contract(project_id, principal)


@router.get("/projects/{project_id}/action-logs")
def list_logs(
    project_id: UUID,
    principal: PrincipalDep,
    service: ActionLogObjectServiceDep,
    filters: Annotated[str | None, Query(description="JSON array of ObjectFilter")] = None,
    sorts: Annotated[str | None, Query(description="JSON array of ObjectSort")] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    return service.list_records(
        project_id,
        principal,
        filters=_filters(filters),
        sorts=_sorts(sorts),
        limit=limit,
        offset=offset,
    )


@router.get("/projects/{project_id}/action-logs/{execution_id}")
def get_log(
    project_id: UUID,
    execution_id: UUID,
    principal: PrincipalDep,
    service: ActionLogObjectServiceDep,
) -> dict[str, Any]:
    return service.get(project_id, execution_id, principal)


@router.post("/projects/{project_id}/action-logs/aggregate")
def aggregate(
    project_id: UUID,
    body: AggregateRequest,
    principal: PrincipalDep,
    service: ActionLogObjectServiceDep,
) -> dict[str, Any]:
    return service.aggregate(
        project_id,
        principal,
        filters=_filters(body.filters),
        group_by=body.groupBy,
        function=body.function,
        property_name=body.property,
        limit=body.limit,
    )
