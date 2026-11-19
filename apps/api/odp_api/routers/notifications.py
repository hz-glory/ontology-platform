"""Tenant in-app notification endpoints (list, unread badge, mark read)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from odp_api.dependencies import NotificationServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import (
    NotificationListResponse,
    NotificationReadAllResponse,
    NotificationResponse,
)
from odp_db.notification_service import NotificationView

router = APIRouter(
    prefix="/api/v1",
    tags=["notifications"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/tenants/{tenant_id}/notifications",
    response_model=NotificationListResponse,
)
def list_notifications_endpoint(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    service: NotificationServiceDep,
    unread_only: Annotated[bool, Query(alias="unreadOnly")] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NotificationListResponse:
    page = service.list_notifications(
        tenant_id,
        principal,
        unread_only=unread_only,
        limit=limit,
        offset=offset,
    )
    return NotificationListResponse(
        items=[_notification_response(item) for item in page.items],
        total=page.total,
        unread=page.unread,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/tenants/{tenant_id}/notifications/{notification_id}/read",
    response_model=NotificationResponse,
)
def mark_notification_read_endpoint(
    tenant_id: uuid.UUID,
    notification_id: uuid.UUID,
    principal: PrincipalDep,
    service: NotificationServiceDep,
) -> NotificationResponse:
    return _notification_response(service.mark_read(tenant_id, notification_id, principal))


@router.post(
    "/tenants/{tenant_id}/notifications/read-all",
    response_model=NotificationReadAllResponse,
)
def mark_all_notifications_read_endpoint(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    service: NotificationServiceDep,
) -> NotificationReadAllResponse:
    updated = service.mark_all_read(tenant_id, principal)
    return NotificationReadAllResponse(updated=updated, unread=0)


def _notification_response(item: NotificationView) -> NotificationResponse:
    return NotificationResponse(
        id=item.id,
        tenant_id=item.tenant_id,
        project_id=item.project_id,
        kind=item.kind,
        title=item.title,
        body=item.body,
        resource_type=item.resource_type,
        resource_id=item.resource_id,
        link_path=item.link_path,
        metadata=item.event_metadata,
        read_at=item.read_at,
        created_at=item.created_at,
    )
