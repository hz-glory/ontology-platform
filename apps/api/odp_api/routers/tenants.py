"""Tenant and member administration endpoints (D9/E4-T5).

All routes resolve the caller through the standard principal boundary
(``dev`` or ``jwt``) and enforce membership/roles server-side. Non-members
receive the same 404 whether the tenant exists or not.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Response

from odp_api.dependencies import PrincipalDep, TenantServiceDep
from odp_api.tenant_schemas import (
    InvitationResponse,
    InviteMemberRequest,
    MemberResponse,
    TenantResponse,
    UpdateMemberRequest,
    UpdateTenantRequest,
)
from odp_core.enums import Role
from odp_db.tenant_service import InviteIssued, TenantView

router = APIRouter(prefix="/api/v1/tenants", tags=["tenants"])

PathTenantId = Annotated[uuid.UUID, Path()]
PathUserId = Annotated[uuid.UUID, Path()]


@router.get("", response_model=list[TenantResponse], responses=None)
def list_tenants(service: TenantServiceDep, principal: PrincipalDep) -> list[TenantResponse]:
    return [_tenant_response(view) for view in service.list_tenants(principal)]


@router.get("/{tenant_id}", response_model=TenantResponse, responses=None)
def get_tenant(
    tenant_id: PathTenantId,
    service: TenantServiceDep,
    principal: PrincipalDep,
) -> TenantResponse:
    return _tenant_response(service.get_tenant(principal, tenant_id))


@router.patch("/{tenant_id}", response_model=TenantResponse, responses=None)
def update_tenant(
    tenant_id: PathTenantId,
    body: UpdateTenantRequest,
    service: TenantServiceDep,
    principal: PrincipalDep,
) -> TenantResponse:
    view = service.update_tenant(
        principal,
        tenant_id,
        name=body.name,
        timezone=body.timezone,
        locale=body.locale,
    )
    service.session.commit()
    return _tenant_response(view)


@router.get("/{tenant_id}/members", response_model=list[MemberResponse], responses=None)
def list_members(
    tenant_id: PathTenantId,
    service: TenantServiceDep,
    principal: PrincipalDep,
) -> list[MemberResponse]:
    return [_member_response(view) for view in service.list_members(principal, tenant_id)]


@router.post("/{tenant_id}/members/invite", response_model=InvitationResponse, responses=None)
def invite_member(
    tenant_id: PathTenantId,
    body: InviteMemberRequest,
    service: TenantServiceDep,
    principal: PrincipalDep,
) -> InvitationResponse:
    issued: InviteIssued = service.invite_member(
        principal,
        tenant_id,
        email=body.email,
        role=Role(body.role),
    )
    service.session.commit()
    return _invitation_response(issued)


@router.patch("/{tenant_id}/members/{user_id}", response_model=MemberResponse, responses=None)
def update_member(
    tenant_id: PathTenantId,
    user_id: PathUserId,
    body: UpdateMemberRequest,
    service: TenantServiceDep,
    principal: PrincipalDep,
) -> MemberResponse:
    view = service.update_member_role(principal, tenant_id, user_id, role=Role(body.role))
    service.session.commit()
    return _member_response(view)


@router.delete("/{tenant_id}/members/{user_id}", status_code=204, responses=None)
def remove_member(
    tenant_id: PathTenantId,
    user_id: PathUserId,
    service: TenantServiceDep,
    principal: PrincipalDep,
) -> Response:
    service.remove_member(principal, tenant_id, user_id)
    service.session.commit()
    return Response(status_code=204)


# -- helpers -------------------------------------------------------------------


def _tenant_response(view: TenantView) -> TenantResponse:
    return TenantResponse(
        id=view.id,
        slug=view.slug,
        name=view.name,
        timezone=view.timezone,
        locale=view.locale,
        created_at=view.created_at,
        role=view.role,
    )


def _member_response(view) -> MemberResponse:
    return MemberResponse(
        user_id=view.user_id,
        email=view.email,
        display_name=view.display_name,
        status=view.user_status,
        role=view.role,
        membership_status=view.membership_status,
        joined_at=view.joined_at,
        last_seen_at=view.last_seen_at,
    )


def _invitation_response(issued: InviteIssued) -> InvitationResponse:
    from odp_core.settings import get_settings

    invitation = issued.invitation
    invite_url = None
    if issued.token:
        invite_url = f"{get_settings().public_web_url}/accept-invite?token={issued.token}"
    return InvitationResponse(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        status=invitation.status,
        expires_at=invitation.expires_at,
        token=issued.token,
        invite_url=invite_url,
    )
