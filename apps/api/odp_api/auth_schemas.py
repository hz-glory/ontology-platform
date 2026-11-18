"""Request/response models for the password authentication endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import Field

from odp_api.schemas import ApiModel


class OidcStatusResponse(ApiModel):
    """Whether this deployment has an active OIDC provider configured."""

    enabled: bool


class OidcCompleteRequest(ApiModel):
    """One-time code from the backend OIDC callback handoff page."""

    code: str = Field(min_length=16, max_length=256)


class OidcBindRequest(ApiModel):
    """Explicit identity binding from account settings (bearer user)."""

    id_token: str = Field(min_length=16, max_length=8192)


class RegisterRequest(ApiModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=255)
    tenant_name: str = Field(min_length=1, max_length=255)
    tenant_slug: str | None = Field(default=None, min_length=1, max_length=63)
    display_name: str | None = Field(default=None, min_length=1, max_length=255)


class LoginRequest(ApiModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class RefreshRequest(ApiModel):
    refresh_token: str = Field(min_length=16, max_length=512)


class LogoutRequest(ApiModel):
    refresh_token: str = Field(min_length=16, max_length=512)


class TokenResponse(ApiModel):
    access_token: str
    refresh_token: str
    access_expires_in: int
    session_id: uuid.UUID
    user_id: uuid.UUID
    tenant_id: uuid.UUID | None
    roles: list[str]


class MeResponse(ApiModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    status: str
    tenant_id: uuid.UUID | None
    email_verified_at: datetime | None
    profile: dict[str, Any] = Field(default_factory=dict)
    # Runtime identity (PRD §5.14 UI): the workspace banner and settings
    # pages read these instead of guessing from membership rows.
    roles: list[str] = Field(default_factory=list)
    actor_type: str = "user"
    grant_id: uuid.UUID | None = None
    grant_scopes: list[str] = Field(default_factory=list)
    grant_expires_at: datetime | None = None


class UpdateMeRequest(ApiModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    profile: dict[str, Any] | None = None


class VerifyEmailRequest(ApiModel):
    token: str = Field(min_length=16, max_length=512)


class EmailOnlyRequest(ApiModel):
    email: str = Field(min_length=5, max_length=255)


class ResetPasswordRequest(ApiModel):
    token: str = Field(min_length=16, max_length=512)
    new_password: str = Field(min_length=1, max_length=255)


class AcceptInviteRequest(ApiModel):
    token: str = Field(min_length=16, max_length=512)
    password: str | None = Field(default=None, min_length=1, max_length=255)
    display_name: str | None = Field(default=None, min_length=1, max_length=255)


class AcceptInviteResponse(ApiModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    tenant_slug: str
    created_user: bool
    session: TokenResponse | None = None


class SessionResponse(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID | None
    status: str
    created_at: datetime
    last_seen_at: datetime | None
    last_ip: str | None
    user_agent: str | None
    expires_at: datetime
