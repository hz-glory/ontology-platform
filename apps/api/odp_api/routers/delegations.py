"""Self-service approval delegation for tenant members."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from fastapi.responses import Response

from odp_api.dependencies import (
    ApprovalDelegationServiceDep,
    PrincipalDep,
    SessionDep,
)
from odp_api.errors import ERROR_RESPONSES, ApiError
from odp_api.tenant_schemas import (
    ApprovalDelegationResponse,
    CreateApprovalDelegationRequest,
)
from odp_db.approval_delegation_service import (
    ApprovalDelegationError,
    DelegationView,
)

router = APIRouter(
    prefix="/api/v1/tenants",
    tags=["tenants"],
    responses=ERROR_RESPONSES,
)


def _response(view: DelegationView) -> ApprovalDelegationResponse:
    now = datetime.now(UTC)
    active = (
        view.revoked_at is None and view.starts_at <= now < view.ends_at
    )
    return ApprovalDelegationResponse(
        id=view.id,
        tenant_id=view.tenant_id,
        from_user_id=view.from_user_id,
        from_email=view.from_email,
        from_display_name=view.from_display_name,
        to_user_id=view.to_user_id,
        to_email=view.to_email,
        to_display_name=view.to_display_name,
        starts_at=view.starts_at,
        ends_at=view.ends_at,
        reason=view.reason,
        revoked_at=view.revoked_at,
        created_at=view.created_at,
        active=active,
    )


def _translate(error: ApprovalDelegationError) -> ApiError:
    return ApiError(
        error.code,
        error.message,
        status_code=error.status_code,
    )


@router.get(
    "/{tenant_id}/approval-delegations",
    response_model=list[ApprovalDelegationResponse],
)
def list_approval_delegations(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    service: ApprovalDelegationServiceDep,
) -> list[ApprovalDelegationResponse]:
    try:
        return [_response(view) for view in service.list_delegations(principal, tenant_id)]
    except ApprovalDelegationError as error:
        raise _translate(error) from error


@router.post(
    "/{tenant_id}/approval-delegations",
    response_model=ApprovalDelegationResponse,
    status_code=201,
)
def create_approval_delegation(
    tenant_id: uuid.UUID,
    body: CreateApprovalDelegationRequest,
    principal: PrincipalDep,
    service: ApprovalDelegationServiceDep,
    session: SessionDep,
) -> ApprovalDelegationResponse:
    try:
        view = service.create_delegation(
            principal,
            tenant_id,
            to_user_id=body.to_user_id,
            starts_at=body.starts_at or datetime.now(UTC),
            ends_at=body.ends_at,
            reason=body.reason,
        )
        session.commit()
        return _response(view)
    except ApprovalDelegationError as error:
        raise _translate(error) from error


@router.delete(
    "/{tenant_id}/approval-delegations/{delegation_id}",
    status_code=204,
)
def revoke_approval_delegation(
    tenant_id: uuid.UUID,
    delegation_id: uuid.UUID,
    principal: PrincipalDep,
    service: ApprovalDelegationServiceDep,
    session: SessionDep,
) -> Response:
    try:
        service.revoke_delegation(principal, tenant_id, delegation_id)
        session.commit()
        return Response(status_code=204)
    except ApprovalDelegationError as error:
        raise _translate(error) from error
