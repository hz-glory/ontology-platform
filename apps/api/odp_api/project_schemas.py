"""Request/response models for project administration endpoints (E4-T7)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from odp_api.schemas import ApiModel

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class ProjectResponse(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    tenant_slug: str
    tenant_name: str
    tenant_timezone: str = "UTC"
    tenant_locale: str = "en"
    slug: str
    name: str
    description: str | None
    status: str
    template_source: str | None
    created_at: datetime
    role: str


class CreateProjectRequest(ApiModel):
    tenant_id: uuid.UUID
    slug: str = Field(min_length=1, max_length=63, pattern=SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    template: str | None = Field(default=None, min_length=1, max_length=100)


class UpdateProjectRequest(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
