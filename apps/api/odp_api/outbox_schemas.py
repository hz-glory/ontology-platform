"""Pydantic models for outbox event inspection and replay."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from odp_api.schemas import ApiModel


class OutboxEventResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    topic: str
    payload: dict[str, Any]
    status: str
    attempts: int
    available_at: datetime
    idempotency_key: str | None = None
    last_error: str | None = None
    processed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    delivery_response: dict[str, Any] | None = None
    delivery_duration_ms: int | None = None


class OutboxEventListResponse(ApiModel):
    items: list[OutboxEventResponse]
    total: int
    limit: int
    offset: int
