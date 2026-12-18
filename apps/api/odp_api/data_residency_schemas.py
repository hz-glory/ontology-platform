"""Schemas for tenant data residency configuration."""

from __future__ import annotations

from odp_api.schemas import ApiModel


class DataResidencyResponse(ApiModel):
    tenant_id: str
    tenant_region: str | None = None
    deployment_region: str | None = None
    override: bool = False
    compliant: bool = True


class DataResidencyRequest(ApiModel):
    data_region: str | None = None
    override: bool = False
