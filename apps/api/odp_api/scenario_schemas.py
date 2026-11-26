"""API schemas for read-only scenario previews (R3-3)."""

from __future__ import annotations

from typing import Any

from odp_api.schemas import ApiModel


class ScenarioPreviewRequest(ApiModel):
    object_type: str
    action_type: str
    parameters: dict[str, Any] = {}
    filters: list[str] = []
    limit: int = 50


class ScenarioPreviewResponse(ApiModel):
    object_type: str
    action_type: str
    matched: int
    scenarios: list[dict[str, Any]]
