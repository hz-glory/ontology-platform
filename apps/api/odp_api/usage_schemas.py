"""Schemas for tenant usage metering and quotas (stage C)."""

from __future__ import annotations

from pydantic import Field

from odp_api.schemas import ApiModel


class UsageMetricResponse(ApiModel):
    metric: str
    used: int
    limit: int | None = None
    percent: float | None = None


class UsageReportResponse(ApiModel):
    tenant_id: str
    period: str
    metrics: list[UsageMetricResponse]


class UsageQuotaRequest(ApiModel):
    limits: dict[str, int] = Field(default_factory=dict)
    enforcement: bool = True


class UsageQuotaResponse(ApiModel):
    tenant_id: str
    limits: dict[str, int]
    enforcement: bool
    updated_by: str | None = None
    updated_at: str | None = None
