"""Request/response schemas for object comments and inline edit (D6)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from odp_api.schemas import ApiModel, ObjectResponse


class ObjectCommentRequest(ApiModel):
    body: str = Field(min_length=1, max_length=4000)
    mentions: list[str] | None = None


class ObjectCommentResponse(ApiModel):
    id: UUID
    object_type: str
    primary_key: str
    author_id: UUID | None = None
    author_name: str
    body: str
    mentions: list[str] = Field(default_factory=list)
    created_at: datetime


class ObjectCommentListResponse(ApiModel):
    items: list[ObjectCommentResponse]


class CommentCountRequest(ApiModel):
    primary_keys: list[str] = Field(min_length=1, max_length=200)


class CommentCountResponse(ApiModel):
    counts: dict[str, int] = Field(default_factory=dict)


class InlineEditRequest(ApiModel):
    action: str = Field(min_length=1)
    property: str = Field(min_length=1)
    value: Any
    idempotency_key: str = Field(min_length=1, max_length=200)


class InlineEditResponse(ApiModel):
    action: str
    execution_id: UUID
    status: str
    object: ObjectResponse
