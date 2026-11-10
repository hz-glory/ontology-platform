"""Tenant group endpoints (D9/E4-T6).

Group names are matched against ``permissions.execute.groups`` and approval
``requiredGroups`` at request time; management is owner/admin only, reads are
open to members. Non-members keep the uniform 404 tenant gate.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, status

from odp_api.dependencies import PrincipalDep, TenantServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.tenant_schemas import (
    CreateGroupRequest,
    GroupMemberResponse,
    GroupMembersRequest,
    GroupResponse,
    UpdateGroupRequest,
)
from odp_db.tenant_service import GroupView, MemberView

router = APIRouter(prefix="/api/v1", tags=["groups"], responses=ERROR_RESPONSES)

PathTenantId = Annotated[uuid.UUID, Path()]
PathGroupId = Annotated[uuid.UUID, Path()]


@router.get(
    "/tenants/{tenant_id}/groups",
    response_model=list[GroupResponse],
)
def list_groups(
    tenant_id: PathTenantId,
    principal: PrincipalDep,
    service: TenantServiceDep,
) -> list[GroupResponse]:
    return [_group_response(view) for view in service.list_groups(principal, tenant_id)]


@router.post(
    "/tenants/{tenant_id}/groups",
    response_model=GroupResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_group(
    tenant_id: PathTenantId,
    body: CreateGroupRequest,
    principal: PrincipalDep,
    service: TenantServiceDep,
) -> GroupResponse:
    view = service.create_group(principal, tenant_id, name=body.name)
    service.session.commit()
    return _group_response(view)


@router.patch(
    "/tenants/{tenant_id}/groups/{group_id}",
    response_model=GroupResponse,
)
def update_group(
    tenant_id: PathTenantId,
    group_id: PathGroupId,
    body: UpdateGroupRequest,
    principal: PrincipalDep,
    service: TenantServiceDep,
) -> GroupResponse:
    view = service.update_group(principal, tenant_id, group_id, name=body.name)
    service.session.commit()
    return _group_response(view)


@router.delete(
    "/tenants/{tenant_id}/groups/{group_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_group(
    tenant_id: PathTenantId,
    group_id: PathGroupId,
    principal: PrincipalDep,
    service: TenantServiceDep,
) -> None:
    service.delete_group(principal, tenant_id, group_id)
    service.session.commit()


@router.get(
    "/tenants/{tenant_id}/groups/{group_id}/members",
    response_model=list[GroupMemberResponse],
)
def list_group_members(
    tenant_id: PathTenantId,
    group_id: PathGroupId,
    principal: PrincipalDep,
    service: TenantServiceDep,
) -> list[GroupMemberResponse]:
    return [
        _group_member_response(view)
        for view in service.list_group_members(principal, tenant_id, group_id)
    ]


@router.put(
    "/tenants/{tenant_id}/groups/{group_id}/members",
    response_model=list[GroupMemberResponse],
)
def set_group_members(
    tenant_id: PathTenantId,
    group_id: PathGroupId,
    body: GroupMembersRequest,
    principal: PrincipalDep,
    service: TenantServiceDep,
) -> list[GroupMemberResponse]:
    views = service.set_group_members(principal, tenant_id, group_id, user_ids=body.user_ids)
    service.session.commit()
    return [_group_member_response(view) for view in views]


# -- helpers --------------------------------------------------------------------


def _group_response(view: GroupView) -> GroupResponse:
    return GroupResponse(
        id=view.id,
        name=view.name,
        member_ids=list(view.member_ids),
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


def _group_member_response(view: MemberView) -> GroupMemberResponse:
    return GroupMemberResponse(
        user_id=view.user_id,
        email=view.email,
        display_name=view.display_name,
        status=view.user_status,
        role=view.role,
        membership_status=view.membership_status,
        joined_at=view.joined_at,
        last_seen_at=view.last_seen_at,
    )
