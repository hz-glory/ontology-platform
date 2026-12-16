"""Schemas for external config assets and branch review (D10)."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from odp_api.schemas import ApiModel


class ExternalConfigRequest(ApiModel):
    kind: str = Field(pattern="^(app|pipeline)$")
    slug: str = Field(min_length=1, max_length=160)
    config: dict[str, Any] = Field(min_length=1)


class ExternalConfigResponse(ApiModel):
    id: str
    kind: str
    slug: str
    config: dict[str, Any]
    revision: int
    updated_by: str
    updated_at: str


class ExternalConfigListResponse(ApiModel):
    items: list[ExternalConfigResponse]


class ExternalPlanResponse(ApiModel):
    branch_id: str
    branch_slug: str | None = None
    reviewed_by: str | None = None
    collections: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    conflicts: list[dict[str, str]] = Field(default_factory=list)
    can_merge: bool = True
