"""Approval inbox and approve/reject/cancel endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import ActionServiceDep, IdempotencyKeyDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.outbox_schemas import OutboxEventListResponse, OutboxEventResponse
from odp_api.schemas import (
    ActionCompensateRequest,
    ActionDecisionRequest,
    ActionExecutionListResponse,
    ActionExecutionResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["action-executions"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/action-executions/inbox",
    response_model=ActionExecutionListResponse,
)
def list_approval_inbox_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: ActionServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ActionExecutionListResponse:
    page = service.list_approval_inbox(
        project_id, principal, limit=limit, offset=offset
    )
    return ActionExecutionListResponse(
        items=[ActionExecutionResponse(**item.to_dict()) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/projects/{project_id}/action-executions",
    response_model=ActionExecutionListResponse,
)
def list_executions_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: ActionServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    status: Annotated[str | None, Query(max_length=32)] = None,
    action_type: Annotated[str | None, Query(max_length=160)] = None,
    actor: Annotated[str | None, Query(max_length=255)] = None,
    target_object_type: Annotated[str | None, Query(max_length=100)] = None,
    target_primary_key: Annotated[str | None, Query(max_length=255)] = None,
    created_from: Annotated[datetime | None, Query()] = None,
    created_to: Annotated[datetime | None, Query()] = None,
) -> ActionExecutionListResponse:
    page = service.list_executions(
        project_id,
        principal,
        status=status,
        action_type=action_type,
        actor=actor,
        target_object_type=target_object_type,
        target_primary_key=target_primary_key,
        created_from=created_from,
        created_to=created_to,
        limit=limit,
        offset=offset,
    )
    return ActionExecutionListResponse(
        items=[ActionExecutionResponse(**item.to_dict()) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/projects/{project_id}/action-executions/{execution_id}",
    response_model=ActionExecutionResponse,
)
def get_execution_endpoint(
    project_id: UUID,
    execution_id: UUID,
    principal: PrincipalDep,
    service: ActionServiceDep,
) -> ActionExecutionResponse:
    execution = service.get_execution(project_id, execution_id, principal)
    return ActionExecutionResponse(**execution.to_dict())


@router.get(
    "/projects/{project_id}/action-executions/{execution_id}/outbox-events",
    response_model=OutboxEventListResponse,
)
def list_execution_outbox_events_endpoint(
    project_id: UUID,
    execution_id: UUID,
    principal: PrincipalDep,
    service: ActionServiceDep,
) -> OutboxEventListResponse:
    events = service.list_execution_outbox_events(project_id, execution_id, principal)
    items = [OutboxEventResponse(**event.to_dict()) for event in events]
    return OutboxEventListResponse(
        items=items,
        total=len(items),
        limit=len(items),
        offset=0,
    )


@router.post(
    "/projects/{project_id}/action-executions/{execution_id}/compensate",
    response_model=ActionExecutionResponse,
)
def compensate_execution_endpoint(
    project_id: UUID,
    execution_id: UUID,
    body: ActionCompensateRequest,
    idempotency_key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: ActionServiceDep,
) -> ActionExecutionResponse:
    execution = service.compensate_execution(
        project_id,
        execution_id,
        body.parameters,
        principal,
        idempotency_key=idempotency_key,
        reason=body.reason,
    )
    return ActionExecutionResponse(**execution.to_dict())


@router.post(
    "/projects/{project_id}/action-executions/{execution_id}/approve",
    response_model=ActionExecutionResponse,
)
def approve_execution_endpoint(
    project_id: UUID,
    execution_id: UUID,
    principal: PrincipalDep,
    service: ActionServiceDep,
    body: ActionDecisionRequest | None = None,
) -> ActionExecutionResponse:
    execution = service.approve_execution(
        project_id,
        execution_id,
        principal,
        comment=body.comment if body is not None else None,
    )
    return ActionExecutionResponse(**execution.to_dict())


@router.post(
    "/projects/{project_id}/action-executions/{execution_id}/reject",
    response_model=ActionExecutionResponse,
)
def reject_execution_endpoint(
    project_id: UUID,
    execution_id: UUID,
    principal: PrincipalDep,
    service: ActionServiceDep,
    body: ActionDecisionRequest | None = None,
) -> ActionExecutionResponse:
    execution = service.reject_execution(
        project_id,
        execution_id,
        principal,
        comment=body.comment if body is not None else None,
    )
    return ActionExecutionResponse(**execution.to_dict())


@router.post(
    "/projects/{project_id}/action-executions/{execution_id}/cancel",
    response_model=ActionExecutionResponse,
)
def cancel_execution_endpoint(
    project_id: UUID,
    execution_id: UUID,
    principal: PrincipalDep,
    service: ActionServiceDep,
    body: ActionDecisionRequest | None = None,
) -> ActionExecutionResponse:
    execution = service.cancel_execution(
        project_id,
        execution_id,
        principal,
        comment=body.comment if body is not None else None,
    )
    return ActionExecutionResponse(**execution.to_dict())
