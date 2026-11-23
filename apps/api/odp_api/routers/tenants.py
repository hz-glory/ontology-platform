"""Tenant and member administration endpoints (D9/E4-T5).

All routes resolve the caller through the standard principal boundary
(``dev`` or ``jwt``) and enforce membership/roles server-side. Non-members
receive the same 404 whether the tenant exists or not.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, cast

from fastapi import APIRouter, Path, Query, Response

from odp_api.dependencies import (
    PrincipalDep,
    SupportGrantServiceDep,
    TenantServiceDep,
    WebhookServiceDep,
)
from odp_api.tenant_schemas import (
    CreateSupportGrantRequest,
    CreateWebhookRequest,
    CreateWebhookResponse,
    InvitationResponse,
    InviteMemberRequest,
    ListSupportGrantsResponse,
    ListWebhooksResponse,
    MemberResponse,
    SupportGrantResponse,
    TenantResponse,
    UpdateMemberRequest,
    UpdateTenantRequest,
    WebhookDeliveryListResponse,
    WebhookDeliveryResponse,
    WebhookResponse,
)
from odp_core.enums import Role
from odp_db.support_grant_service import SupportGrantCreated, SupportGrantView
from odp_db.tenant_service import InviteIssued, TenantView
from odp_db.webhook_service import WebhookSubscription, mask_secret

router = APIRouter(prefix="/api/v1/tenants", tags=["tenants"])

PathTenantId = Annotated[uuid.UUID, Path()]
PathUserId = Annotated[uuid.UUID, Path()]
PathGrantId = Annotated[uuid.UUID, Path()]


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


# -- FDE support grants (PRD §5.14) --------------------------------------------


@router.post("/{tenant_id}/support-grants", response_model=SupportGrantResponse, responses=None)
def create_support_grant(
    tenant_id: PathTenantId,
    body: CreateSupportGrantRequest,
    service: SupportGrantServiceDep,
    principal: PrincipalDep,
) -> SupportGrantResponse:
    created = service.create_grant(
        principal,
        tenant_id,
        email=body.email,
        scopes=body.scopes,
        days=body.days,
        project_id=body.project_id,
    )
    service.session.commit()
    return _grant_response(created)


@router.get(
    "/{tenant_id}/support-grants",
    response_model=ListSupportGrantsResponse,
    responses=None,
)
def list_support_grants(
    tenant_id: PathTenantId,
    service: SupportGrantServiceDep,
    principal: PrincipalDep,
) -> ListSupportGrantsResponse:
    views = service.list_grants(principal, tenant_id)
    service.session.rollback()
    return ListSupportGrantsResponse(grants=[_grant_view_response(view) for view in views])


@router.post(
    "/{tenant_id}/support-grants/{grant_id}/revoke",
    response_model=SupportGrantResponse,
    responses=None,
)
def revoke_support_grant(
    tenant_id: PathTenantId,
    grant_id: PathGrantId,
    service: SupportGrantServiceDep,
    principal: PrincipalDep,
) -> SupportGrantResponse:
    view = service.revoke_grant(principal, tenant_id, grant_id)
    service.session.commit()
    return _grant_view_response(view)


# -- Webhook subscriptions (PRD §2.2 P1) --------------------------------------


@router.post("/{tenant_id}/webhooks", response_model=CreateWebhookResponse, responses=None)
def create_webhook(
    tenant_id: PathTenantId,
    body: CreateWebhookRequest,
    service: WebhookServiceDep,
    principal: PrincipalDep,
) -> CreateWebhookResponse:
    subscription, secret = service.create_subscription(
        tenant_id=tenant_id,
        name=body.name,
        url=body.url,
        topics=body.topics,
        project_id=body.project_id,
        principal=principal,
    )
    service.session.commit()
    return cast(CreateWebhookResponse, _webhook_response(subscription, secret=secret, create=True))


@router.get("/{tenant_id}/webhooks", response_model=ListWebhooksResponse, responses=None)
def list_webhooks(
    tenant_id: PathTenantId,
    service: WebhookServiceDep,
    principal: PrincipalDep,
) -> ListWebhooksResponse:
    rows = service.list_subscriptions(tenant_id)
    service.session.rollback()
    return ListWebhooksResponse(webhooks=[_webhook_response(row) for row in rows])


@router.get(
    "/{tenant_id}/webhook-deliveries",
    response_model=WebhookDeliveryListResponse,
)
def list_webhook_deliveries(
    tenant_id: PathTenantId,
    service: WebhookServiceDep,
    principal: PrincipalDep,
    subscription_id: Annotated[uuid.UUID | None, Query(alias="subscriptionId")] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
    dlq: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WebhookDeliveryListResponse:
    items, total = service.list_deliveries(
        tenant_id,
        principal,
        subscription_id=subscription_id,
        status=status,
        dlq=dlq,
        limit=limit,
        offset=offset,
    )
    service.session.rollback()
    return WebhookDeliveryListResponse(
        items=[WebhookDeliveryResponse(**item.to_dict()) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{tenant_id}/webhook-deliveries/{delivery_id}/retry",
    response_model=WebhookDeliveryResponse,
)
def retry_webhook_delivery(
    tenant_id: PathTenantId,
    delivery_id: uuid.UUID,
    service: WebhookServiceDep,
    principal: PrincipalDep,
) -> WebhookDeliveryResponse:
    view = service.retry_delivery(tenant_id, delivery_id, principal)
    service.session.commit()
    return WebhookDeliveryResponse(**view.to_dict())


@router.post(
    "/{tenant_id}/webhooks/{webhook_id}/revoke",
    response_model=WebhookResponse,
    responses=None,
)
def revoke_webhook(
    tenant_id: PathTenantId,
    webhook_id: PathGrantId,
    service: WebhookServiceDep,
    principal: PrincipalDep,
) -> WebhookResponse:
    row = service.revoke_subscription(tenant_id, webhook_id, principal)
    service.session.commit()
    return _webhook_response(row)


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


def _grant_response(created: SupportGrantCreated) -> SupportGrantResponse:
    return _grant_view_response(created.grant, invite_token=created.invite_token)


def _grant_view_response(
    view: SupportGrantView,
    *,
    invite_token: str | None = None,
) -> SupportGrantResponse:
    return SupportGrantResponse(
        id=view.id,
        tenant_id=view.tenant_id,
        project_id=view.project_id,
        email=view.email,
        user_id=view.user_id,
        scopes=view.scopes,
        expires_at=view.expires_at,
        status=view.status,
        created_at=view.created_at,
        revoked_at=view.revoked_at,
        invite_token=invite_token,
    )


def _webhook_response(
    row: WebhookSubscription,
    *,
    secret: str | None = None,
    create: bool = False,
) -> WebhookResponse | CreateWebhookResponse:
    payload: dict[str, Any] = {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "project_id": row.project_id,
        "name": row.name,
        "url": row.url,
        "secret_masked": mask_secret(row.secret),
        "topics": row.topics,
        "status": row.status,
        "failure_count": row.failure_count,
        "last_delivered_at": row.last_delivered_at,
        "created_at": row.created_at,
    }
    if create:
        return CreateWebhookResponse.model_validate({**payload, "secret": secret or ""})
    return WebhookResponse.model_validate(payload)
