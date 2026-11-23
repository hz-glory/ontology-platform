"""Request/response models for tenant and member administration endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from odp_api.schemas import ApiModel


class TenantResponse(ApiModel):
    id: uuid.UUID
    slug: str
    name: str
    timezone: str
    locale: str
    created_at: datetime
    role: str | None = None


class UpdateTenantRequest(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    locale: str | None = Field(default=None, min_length=2, max_length=16)


class ApprovalDelegationResponse(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    from_user_id: uuid.UUID
    from_email: str
    from_display_name: str | None = None
    to_user_id: uuid.UUID
    to_email: str
    to_display_name: str | None = None
    starts_at: datetime
    ends_at: datetime
    reason: str | None = None
    revoked_at: datetime | None = None
    created_at: datetime
    active: bool = True


class CreateApprovalDelegationRequest(ApiModel):
    to_user_id: uuid.UUID
    starts_at: datetime | None = None
    ends_at: datetime
    reason: str | None = Field(default=None, max_length=512)


class MemberResponse(ApiModel):
    user_id: uuid.UUID
    email: str
    display_name: str | None
    status: str
    role: str
    membership_status: str
    joined_at: datetime
    last_seen_at: datetime | None


class InviteMemberRequest(ApiModel):
    email: str = Field(min_length=5, max_length=255)
    role: str = Field(default="viewer", pattern="^(owner|admin|builder|operator|viewer|auditor)$")


class InvitationResponse(ApiModel):
    id: uuid.UUID
    email: str
    role: str
    status: str
    expires_at: datetime
    token: str | None = None
    invite_url: str | None = None


class UpdateMemberRequest(ApiModel):
    role: str = Field(pattern="^(owner|admin|builder|operator|viewer|auditor)$")


class CreateSupportGrantRequest(ApiModel):
    """FDE support grant creation (PRD §5.14): scoped, max 30 days."""

    email: str = Field(min_length=5, max_length=255)
    scopes: list[str] = Field(min_length=1)
    days: int = Field(ge=1, le=30)
    project_id: uuid.UUID


class SupportGrantResponse(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    email: str
    user_id: uuid.UUID | None = None
    scopes: list[str]
    expires_at: datetime
    status: str
    created_at: datetime
    revoked_at: datetime | None = None
    # Returned on creation when the FDE had no account yet: the owner should
    # hand this token to the FDE to accept the viewer invitation.
    invite_token: str | None = None


class ListSupportGrantsResponse(ApiModel):
    grants: list[SupportGrantResponse]


class CreateWebhookRequest(ApiModel):
    """Tenant webhook subscription (PRD §2.2 P1)."""

    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=2048)
    topics: list[str] = Field(min_length=1, max_length=30)
    project_id: uuid.UUID | None = None


class WebhookResponse(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    project_id: uuid.UUID | None = None
    name: str
    url: str
    secret_masked: str
    topics: list[str]
    status: str
    failure_count: int
    last_delivered_at: datetime | None = None
    created_at: datetime


class CreateWebhookResponse(WebhookResponse):
    # Signing secret is shown exactly once, like API key material.
    secret: str


class ListWebhooksResponse(ApiModel):
    webhooks: list[WebhookResponse]


class WebhookDeliveryResponse(ApiModel):
    id: uuid.UUID
    subscription_id: uuid.UUID
    subscription_name: str
    outbox_event_id: uuid.UUID
    topic: str
    status: str
    attempts: int
    response_status: int | None = None
    last_error: str | None = None
    available_at: datetime
    created_at: datetime
    updated_at: datetime
    dlq: bool = False


class WebhookDeliveryListResponse(ApiModel):
    items: list[WebhookDeliveryResponse]
    total: int
    limit: int
    offset: int


class GroupResponse(ApiModel):
    id: uuid.UUID
    name: str
    member_ids: list[uuid.UUID]
    created_at: datetime
    updated_at: datetime


class ApiKeyResponse(ApiModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    status: str
    expires_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime


class ApiKeyCreatedResponse(ApiKeyResponse):
    """The raw key secret is returned exactly once, at creation."""

    key: str


class CreateApiKeyRequest(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] = Field(min_length=1)
    expires_at: datetime | None = None


class CreateGroupRequest(ApiModel):
    name: str = Field(min_length=1, max_length=255)


class UpdateGroupRequest(ApiModel):
    name: str = Field(min_length=1, max_length=255)


class GroupMemberResponse(ApiModel):
    user_id: uuid.UUID
    email: str
    display_name: str | None
    status: str
    role: str
    membership_status: str
    joined_at: datetime
    last_seen_at: datetime | None


class GroupMembersRequest(ApiModel):
    user_ids: list[uuid.UUID] = Field(max_length=1000)
