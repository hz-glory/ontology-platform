"""Schemas for governed external agent gateway (E6)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import Field

from odp_api.schemas import ApiModel


class GatewayRegisterRequest(ApiModel):
    name: str = Field(min_length=1, max_length=160)
    allowed_tools: list[str] = Field(min_length=1)


class GatewayRegisterResponse(ApiModel):
    client_id: str
    name: str
    secret: str
    allowed_tools: list[str]
    status: str


class GatewayClientResponse(ApiModel):
    client_id: str
    name: str
    allowed_tools: list[str]
    status: str
    created_by: str
    last_used_at: str | None = None
    calls: int = 0
    by_tool: dict[str, int] = Field(default_factory=dict)


class GatewayClientListResponse(ApiModel):
    items: list[GatewayClientResponse]


class GatewayInvokeRequest(ApiModel):
    client_id: UUID
    secret: str = Field(min_length=8)
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
