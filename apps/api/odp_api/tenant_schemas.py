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
