"""Object event timeline endpoints (R4-5b)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import EventServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["events"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/objects/{object_type}/{primary_key}/timeline")
def get_timeline(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    principal: PrincipalDep,
    service: EventServiceDep,
    from_at: Annotated[str | None, Query(alias="from")] = None,
    to_at: Annotated[str | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> dict[str, Any]:
    return service.timeline(
        project_id,
        object_type,
        primary_key,
        principal,
        from_at=from_at,
        to_at=to_at,
        limit=limit,
    )
