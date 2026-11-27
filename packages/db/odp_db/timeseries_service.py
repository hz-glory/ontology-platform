"""Time-series point queries over object properties (R4-5a)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.object_service import ObjectService


class TimeSeriesService:
    """Read and range-filter declared time-series properties."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def points(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        property_name: str,
        principal: Principal,
        *,
        from_at: str | None = None,
        to_at: str | None = None,
        limit: int = 1000,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        if limit < 1 or limit > 10_000:
            raise ValueError("limit must be between 1 and 10000")
        view = ObjectService(self.session).get_object(
            project_id, object_type, primary_key, principal
        )
        raw = view.data.get(property_name)
        if not isinstance(raw, list):
            return {
                "objectType": object_type,
                "primaryKey": primary_key,
                "property": property_name,
                "points": [],
                "count": 0,
            }
        lower = _parse(from_at) if from_at else None
        upper = _parse(to_at) if to_at else None
        points = []
        for point in raw:
            if not isinstance(point, dict):
                continue
            moment = _parse(point.get("at"))
            if moment is None:
                continue
            if lower is not None and moment < lower:
                continue
            if upper is not None and moment > upper:
                continue
            points.append(point)
        points.sort(key=lambda item: str(item.get("at")))
        selected = points[:limit]
        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "property": property_name,
            "points": selected,
            "count": len(points),
        }


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
