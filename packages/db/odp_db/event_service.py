"""Timeline of timestamped objects linked to an anchor object (R4-5b)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.models import ObjectLink, ObjectRecord
from odp_db.object_service import ObjectService


class EventService:
    """Read a time-ordered view of linked, timestamped objects."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def timeline(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
        *,
        from_at: str | None = None,
        to_at: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        if limit < 1 or limit > 1000:
            raise ValueError("limit must be between 1 and 1000")
        anchor = ObjectService(self.session).get_object(
            project_id, object_type, primary_key, principal
        )

        links = self.session.execute(
            select(ObjectLink).where(
                ObjectLink.project_id == project_id,
                or_(
                    ObjectLink.from_object_id == anchor.id,
                    ObjectLink.to_object_id == anchor.id,
                ),
            )
        ).scalars().all()
        if not links:
            return {"objectType": object_type, "primaryKey": primary_key, "events": []}

        by_target = {
            link.to_object_id: link for link in links if link.from_object_id == anchor.id
        }
        by_source = {
            link.from_object_id: link for link in links if link.to_object_id == anchor.id
        }
        related_ids = set(by_target) | set(by_source)
        records = self.session.execute(
            select(ObjectRecord).where(
                ObjectRecord.id.in_(related_ids),
                ObjectRecord.deleted_at.is_(None),
            )
        ).scalars().all()

        lower = _parse(from_at) if from_at else None
        upper = _parse(to_at) if to_at else None
        events: list[dict[str, Any]] = []
        for record in records:
            at = _first_timestamp(dict(record.data))
            if at is None:
                continue
            moment = _parse(at)
            if moment is None:
                continue
            if lower is not None and moment < lower:
                continue
            if upper is not None and moment > upper:
                continue
            link = by_target.get(record.id)
            direction = "outgoing" if link is not None else "incoming"
            if link is None:
                link = by_source.get(record.id)
            events.append(
                {
                    "at": at,
                    "linkType": link.link_type if link is not None else "",
                    "direction": direction,
                    "objectType": record.object_type,
                    "primaryKey": record.primary_key,
                    "title": record.title,
                }
            )
        events.sort(key=lambda item: item["at"], reverse=True)
        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "events": events[:limit],
        }


def _first_timestamp(data: dict[str, Any]) -> str | None:
    for key in ("at", "timestamp", "createdAt", "requestedAt", "decidedAt", "closedAt"):
        value = data.get(key)
        if isinstance(value, str) and _parse(value) is not None:
            return value
    return None


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
