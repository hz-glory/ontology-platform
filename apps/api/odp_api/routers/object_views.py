"""Object view definitions authored by FDE in the ontology pack (R3-1)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import ObjectViewServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.object_view_schemas import (
    ObjectViewListResponse,
    ObjectViewResponse,
    from_config,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["object-views"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/object-views",
    response_model=ObjectViewListResponse,
)
def list_object_views(
    project_id: UUID,
    principal: PrincipalDep,
    service: ObjectViewServiceDep,
) -> ObjectViewListResponse:
    return ObjectViewListResponse(
        items=[from_config(item) for item in service.list_views(project_id, principal)]
    )


@router.get(
    "/projects/{project_id}/object-views/{name}",
    response_model=ObjectViewResponse,
)
def get_object_view(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: ObjectViewServiceDep,
) -> ObjectViewResponse:
    return from_config(service.get_view(project_id, name, principal))
