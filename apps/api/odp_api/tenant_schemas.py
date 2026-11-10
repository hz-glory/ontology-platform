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
