"""Tenant-level audit center endpoints (list, filters, facets, CSV export)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from odp_api.dependencies import AuditServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import (
    AuditEventListResponse,
    AuditEventResponse,
    AuditFacetsResponse,
    AuditFacetValueResponse,
)
from odp_db.audit_service import AuditEventView, AuditFilters

router = APIRouter(
    prefix="/api/v1",
    tags=["audit"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/tenants/{tenant_id}/audit-events",
    response_model=AuditEventListResponse,
)
def list_audit_events_endpoint(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    service: AuditServiceDep,
    from_at: Annotated[datetime | None, Query(alias="from")] = None,
    to_at: Annotated[datetime | None, Query(alias="to")] = None,
    event_type: Annotated[str | None, Query(alias="eventType", max_length=80)] = None,
    actor_type: Annotated[str | None, Query(alias="actorType", max_length=32)] = None,
    actor_id: Annotated[uuid.UUID | None, Query(alias="actorId")] = None,
    resource_type: Annotated[str | None, Query(alias="resourceType", max_length=80)] = None,
    resource_id: Annotated[str | None, Query(alias="resourceId", max_length=255)] = None,
    project_id: Annotated[uuid.UUID | None, Query(alias="projectId")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditEventListResponse:
    page = service.list_events(
        tenant_id,
        principal,
        _filters(
            from_at=from_at,
            to_at=to_at,
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            resource_type=resource_type,
            resource_id=resource_id,
            project_id=project_id,
        ),
        limit=limit,
        offset=offset,
    )
    return AuditEventListResponse(
        items=[_event_response(item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        facets=AuditFacetsResponse(
            event_types=[
                AuditFacetValueResponse(value=item.value, count=item.count)
                for item in page.facets.event_types
            ],
            actor_types=[
                AuditFacetValueResponse(value=item.value, count=item.count)
                for item in page.facets.actor_types
            ],
            resource_types=[
                AuditFacetValueResponse(value=item.value, count=item.count)
                for item in page.facets.resource_types
            ],
        ),
    )


@router.get(
    "/tenants/{tenant_id}/audit-events/export.csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}, "description": "Filtered audit events"}},
)
def export_audit_events_endpoint(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    service: AuditServiceDep,
    from_at: Annotated[datetime | None, Query(alias="from")] = None,
    to_at: Annotated[datetime | None, Query(alias="to")] = None,
    event_type: Annotated[str | None, Query(alias="eventType", max_length=80)] = None,
    actor_type: Annotated[str | None, Query(alias="actorType", max_length=32)] = None,
    actor_id: Annotated[uuid.UUID | None, Query(alias="actorId")] = None,
    resource_type: Annotated[str | None, Query(alias="resourceType", max_length=80)] = None,
    resource_id: Annotated[str | None, Query(alias="resourceId", max_length=255)] = None,
    project_id: Annotated[uuid.UUID | None, Query(alias="projectId")] = None,
) -> StreamingResponse:
    rows = service.iter_export(
        tenant_id,
        principal,
        _filters(
            from_at=from_at,
            to_at=to_at,
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            resource_type=resource_type,
            resource_id=resource_id,
            project_id=project_id,
        ),
    )
    filename = f"audit-events-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.csv"
    return StreamingResponse(
        rows,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


def _filters(
    *,
    from_at: datetime | None,
    to_at: datetime | None,
    event_type: str | None,
    actor_type: str | None,
    actor_id: uuid.UUID | None,
    resource_type: str | None,
    resource_id: str | None,
    project_id: uuid.UUID | None,
) -> AuditFilters:
    return AuditFilters(
        from_at=from_at,
        to_at=to_at,
        event_type=_clean(event_type),
        actor_type=_clean(actor_type),
        actor_id=actor_id,
        resource_type=_clean(resource_type),
        resource_id=_clean(resource_id),
        project_id=project_id,
    )


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _event_response(item: AuditEventView) -> AuditEventResponse:
    return AuditEventResponse(
        id=item.id,
        project_id=item.project_id,
        actor_type=item.actor_type,
        actor_id=item.actor_id,
        event_type=item.event_type,
        resource_type=item.resource_type,
        resource_id=item.resource_id,
        before=item.before,
        after=item.after,
        metadata=item.event_metadata,
        grant_id=item.grant_id,
        ip=item.ip,
        user_agent=item.user_agent,
        created_at=item.created_at,
    )
