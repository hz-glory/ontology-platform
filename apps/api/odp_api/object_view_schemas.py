"""API schemas for config-as-code object views (R3-1)."""

from __future__ import annotations

from typing import Any

from odp_api.schemas import ApiModel


class ObjectViewResponse(ApiModel):
    api_name: str
    display_name: str
    description: str | None = None
    object_type: str
    kind: str = "table"
    columns: list[str]
    filters: list[str]
    sort: str | None = None
    actions: list[str]
    link_types: list[str]


class ObjectViewListResponse(ApiModel):
    items: list[ObjectViewResponse]


def from_config(config: dict[str, Any]) -> ObjectViewResponse:
    return ObjectViewResponse(
        api_name=str(config.get("apiName") or ""),
        display_name=str(config.get("displayName") or ""),
        description=config.get("description") if isinstance(config.get("description"), str) else None,
        object_type=str(config.get("objectType") or ""),
        kind=str(config.get("kind") or "table"),
        columns=[str(item) for item in config.get("columns") or []],
        filters=[str(item) for item in config.get("filters") or []],
        sort=config.get("sort") if isinstance(config.get("sort"), str) else None,
        actions=[str(item) for item in config.get("actions") or []],
        link_types=[str(item) for item in config.get("linkTypes") or []],
    )
