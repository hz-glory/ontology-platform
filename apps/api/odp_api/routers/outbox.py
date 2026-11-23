"""Outbox event listing, detail, and dead-letter replay endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import OutboxServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.outbox_schemas import OutboxEventListResponse, OutboxEventResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["outbox"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/tenants/{tenant_id}/outbox-events",
    response_model=OutboxEventListResponse,
)
def list_tenant_outbox_events_endpoint(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: OutboxServiceDep,
    project_id: Annotated[UUID | None, Query(alias="projectId")] = None,
    status: Annotated[str | None, Query()] = None,
    topic: Annotated[str | None, Query(max_length=120)] = None,
    dlq: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OutboxEventListResponse:
    page = service.list_tenant_events(
        tenant_id,
        principal,
        project_id=project_id,
        status=status,
        topic=topic,
        dlq=dlq,
        limit=limit,
        offset=offset,
    )
    return OutboxEventListResponse(
        items=[OutboxEventResponse(**item.to_dict()) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/projects/{project_id}/outbox-events",
    response_model=OutboxEventListResponse,
)
def list_outbox_events_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OutboxServiceDep,
    status: Annotated[str | None, Query()] = None,
    topic: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OutboxEventListResponse:
    page = service.list_events(
        project_id,
        principal,
        status=status,
        topic=topic,
        limit=limit,
        offset=offset,
    )
    return OutboxEventListResponse(
        items=[OutboxEventResponse(**item.to_dict()) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/projects/{project_id}/outbox-events/{event_id}",
    response_model=OutboxEventResponse,
)
def get_outbox_event_endpoint(
    project_id: UUID,
    event_id: UUID,
    principal: PrincipalDep,
    service: OutboxServiceDep,
) -> OutboxEventResponse:
    view = service.get_event(project_id, event_id, principal)
    return OutboxEventResponse(**view.to_dict())


@router.post(
    "/projects/{project_id}/outbox-events/{event_id}/replay",
    response_model=OutboxEventResponse,
)
def replay_outbox_event_endpoint(
    project_id: UUID,
    event_id: UUID,
    principal: PrincipalDep,
    service: OutboxServiceDep,
) -> OutboxEventResponse:
    view = service.replay_event(project_id, event_id, principal)
    return OutboxEventResponse(**view.to_dict())
