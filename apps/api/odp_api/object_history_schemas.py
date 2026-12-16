"""Schemas for read-only object history snapshots (D8)."""

from __future__ import annotations

from typing import Any

from odp_api.schemas import ApiModel


class ObjectSnapshotResponse(ApiModel):
    revision: int
    event_type: str
    actor_type: str
    actor_id: str | None = None
    created_at: str
    title: str
    deleted_at: str | None = None
    data: dict[str, Any]


class ObjectHistoryListResponse(ApiModel):
    total: int
    items: list[ObjectSnapshotResponse]


class ObjectHistorySnapshotResponse(ApiModel):
    snapshot: ObjectSnapshotResponse
    current_revision: int
    changes: list[dict[str, Any]]
