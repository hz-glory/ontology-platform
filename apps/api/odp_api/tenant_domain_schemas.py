"""Schemas for tenant custom domains (stage C)."""

from __future__ import annotations

from pydantic import Field

from odp_api.schemas import ApiModel


class TenantDomainRequest(ApiModel):
    domain: str = Field(min_length=3, max_length=255)


class DomainVerifyRequest(ApiModel):
    token: str = Field(min_length=16, max_length=64)


class TenantDomainResponse(ApiModel):
    id: str
    domain: str
    status: str
    verification_token: str | None = None
    verified_at: str | None = None
    created_by: str


class TenantDomainListResponse(ApiModel):
    items: list[TenantDomainResponse]
