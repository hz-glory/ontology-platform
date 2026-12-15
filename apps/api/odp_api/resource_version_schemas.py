"""Schemas for fine-grained resource version history and rollback (D7)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from odp_api.schemas import ApiModel


class ResourceVersionEntryResponse(ApiModel):
    version: int
    revision: int
    status: str
    published_at: datetime | None = None
    found: bool
    config: dict[str, Any] | None = None


class ResourceVersionListResponse(ApiModel):
    items: list[ResourceVersionEntryResponse]


class ResourceVersionDiffRequest(ApiModel):
    from_version: int = Field(ge=1)
    to_version: int = Field(ge=1)


class ResourceVersionDiffResponse(ApiModel):
    kind: str
    api_name: str
    from_version: int
    to_version: int
    changes: list[dict[str, Any]] = Field(default_factory=list)
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None


class ResourceVersionRollbackRequest(ApiModel):
    version: int = Field(ge=1)
    expected_revision: int = Field(ge=1)


class ResourceVersionRollbackResponse(ApiModel):
    kind: str
    api_name: str
    rolled_back_from_version: int
    draft_version: int
    revision: int
    resource: dict[str, Any]
