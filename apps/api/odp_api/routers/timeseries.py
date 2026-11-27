"""Time-series point endpoints (R4-5a)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import PrincipalDep, TimeSeriesServiceDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["timeseries"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/timeseries/{property_name}"
)
def get_points(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    property_name: str,
    principal: PrincipalDep,
    service: TimeSeriesServiceDep,
    from_at: Annotated[str | None, Query(alias="from")] = None,
    to_at: Annotated[str | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=10_000)] = 1000,
) -> dict[str, Any]:
    return service.points(
        project_id,
        object_type,
        primary_key,
        property_name,
        principal,
        from_at=from_at,
        to_at=to_at,
        limit=limit,
    )
