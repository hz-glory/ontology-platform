"""Approval inbox and approve/reject/cancel endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import ActionServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import (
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
