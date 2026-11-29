"""General revert endpoints for action executions (N2)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from odp_api.dependencies import IdempotencyKeyDep, PrincipalDep, RevertServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import ActionExecutionResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["action-reverts"],
    responses=ERROR_RESPONSES,
)


class RevertRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2048)
    force: bool = False


@router.get("/projects/{project_id}/action-executions/{execution_id}/revert-plan")
def revert_plan(
    project_id: UUID,
    execution_id: UUID,
    principal: PrincipalDep,
    service: RevertServiceDep,
    force: Annotated[
        bool,
        Query(description="Allow reverting records edited after the original execution."),
    ] = False,
) -> dict[str, Any]:
    return service.build_plan(project_id, execution_id, principal, force=force)


@router.post("/projects/{project_id}/action-executions/{execution_id}/revert")
def revert_execution(
    project_id: UUID,
    execution_id: UUID,
    principal: PrincipalDep,
    service: RevertServiceDep,
    idempotency_key: IdempotencyKeyDep,
    body: RevertRequest | None = None,
) -> ActionExecutionResponse:
    result = service.revert(
        project_id,
        execution_id,
        principal,
        idempotency_key=idempotency_key,
        reason=body.reason if body else None,
        force=body.force if body else False,
    )
    return ActionExecutionResponse(**result)
