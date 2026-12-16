"""Read-only object history snapshots, point-in-time diff and export (D8)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Query, Response

from odp_api.dependencies import ObjectHistoryServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.object_history_schemas import (
    ObjectHistoryListResponse,
    ObjectHistorySnapshotResponse,
    ObjectSnapshotResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["object-history"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/history",
    response_model=ObjectHistoryListResponse,
)
def list_history(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    principal: PrincipalDep,
    service: ObjectHistoryServiceDep,
    limit: int = Query(default=50, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> ObjectHistoryListResponse:
    total, items = service.list_snapshots(
        project_id, object_type, primary_key, principal, limit=limit, offset=offset
    )
    return ObjectHistoryListResponse(
        total=total, items=[ObjectSnapshotResponse(**item.to_dict()) for item in items]
    )


@router.get(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/history/snapshot",
    response_model=ObjectHistorySnapshotResponse,
)
def history_snapshot(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    principal: PrincipalDep,
    service: ObjectHistoryServiceDep,
    revision: int | None = Query(default=None, ge=1),
    at: datetime | None = None,
) -> ObjectHistorySnapshotResponse:
    result = service.snapshot_at(
        project_id, object_type, primary_key, principal, revision=revision, at=at
    )
    return ObjectHistorySnapshotResponse(**result)


@router.get(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/history/export",
    response_class=Response,
)
def export_history(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    principal: PrincipalDep,
    service: ObjectHistoryServiceDep,
    format: str = Query(default="json", pattern="^(json|csv)$"),
) -> Response:
    payload = service.export(
        project_id, object_type, primary_key, principal, format=format
    )
    media_type = "text/csv; charset=utf-8" if format == "csv" else "application/json"
    filename = f"{object_type}-{primary_key}-history.{format}"
    return Response(
        content=payload,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
