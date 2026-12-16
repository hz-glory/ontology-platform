"""Read-only object history snapshots reconstructed from object audit (D8).

Every object write audit carries a full ``before``/``after`` ObjectView with its
revision. This service replays those snapshots to answer "what did this object
look like at that time?", diffs a snapshot against the current state and
exports the timeline. Nothing here writes objects or audits.
"""

from __future__ import annotations

import csv
import io
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.models import AuditEvent, Project
from odp_db.object_service import (
    ObjectView,
    apply_cell_markings,
    apply_field_masking,
    apply_markings,
    apply_view_derived,
)

_OBJECT_EVENTS = frozenset({"object.created", "object.updated", "object.archived", "object.restored"})
_MAX_SNAPSHOTS = 1_000


class ObjectHistoryError(ValueError):
    code = "OBJECT_HISTORY_ERROR"
    status_code = 400

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class ObjectHistoryNotFound(ObjectHistoryError):
    code = "OBJECT_HISTORY_NOT_FOUND"
    status_code = 404


@dataclass(frozen=True, slots=True)
class ObjectSnapshot:
    revision: int
    event_type: str
    actor_type: str
    actor_id: uuid.UUID | None
    created_at: datetime
    data: dict[str, Any]
    title: str
    deleted_at: datetime | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "revision": self.revision,
            "eventType": self.event_type,
            "actorType": self.actor_type,
            "actorId": str(self.actor_id) if self.actor_id else None,
            "createdAt": self.created_at.isoformat(),
            "title": self.title,
            "deletedAt": self.deleted_at.isoformat() if self.deleted_at else None,
            "data": self.data,
        }


def _diff_values(before: Any, after: Any, path: str, changes: list[dict[str, Any]]) -> None:
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            child = f"{path}.{key}" if path else str(key)
            if key not in before:
                changes.append({"path": child, "changeType": "added", "after": after[key]})
            elif key not in after:
                changes.append({"path": child, "changeType": "removed", "before": before[key]})
            else:
                _diff_values(before[key], after[key], child, changes)
        return
    if before != after:
        changes.append({"path": path, "changeType": "changed", "before": before, "after": after})


class ObjectHistoryService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _context(
        self, project_id: uuid.UUID, object_type: str, primary_key: str, principal: Principal
    ) -> tuple[Project, ObjectView, dict[str, Any]]:
        project = self.session.scalar(select(Project).where(Project.id == project_id))
        if project is None or (principal.tenant_id and project.tenant_id != principal.tenant_id):
            raise ObjectHistoryNotFound(f"project not found: {project_id}")
        from odp_db.object_service import ObjectService

        current = ObjectService(self.session).get_object(
            project.id, object_type, primary_key, principal
        )

        config = ObjectService(self.session)._published_object_config(
            project.id, object_type, principal
        )
        assert isinstance(config, dict)
        return project, current, config

    def _mask(
        self, view: ObjectView, config: dict[str, Any], principal: Principal
    ) -> ObjectView | None:
        masked = apply_markings(
            apply_field_masking(
                apply_view_derived(apply_cell_markings(view, principal), config),
                config,
                principal,
            ),
            config,
            principal,
        )
        return masked

    def _events(self, project_id: uuid.UUID, object_id: uuid.UUID) -> list[AuditEvent]:
        return list(
            self.session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.project_id == project_id,
                    AuditEvent.resource_type == "object",
                    AuditEvent.resource_id == str(object_id),
                    AuditEvent.event_type.in_(_OBJECT_EVENTS),
                )
                .order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
            ).all()
        )

    def _snapshot(
        self, event: AuditEvent, config: dict[str, Any], principal: Principal
    ) -> ObjectSnapshot | None:
        after = event.after if isinstance(event.after, dict) else None
        if after is None:
            return None
        view = self._mask(ObjectView.from_dict(after), config, principal)
        if view is None:
            return None
        return ObjectSnapshot(
            revision=view.revision,
            event_type=event.event_type,
            actor_type=event.actor_type,
            actor_id=event.actor_id,
            created_at=event.created_at,
            data=view.data,
            title=view.title,
            deleted_at=view.deleted_at,
        )

    def list_snapshots(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, tuple[ObjectSnapshot, ...]]:
        require_role(principal, MEMBER_ROLES)
        if limit < 1 or limit > _MAX_SNAPSHOTS or offset < 0:
            raise ObjectHistoryError("limit must be 1..1000 and offset >= 0")
        project, current, config = self._context(project_id, object_type, primary_key, principal)
        snapshots = [
            snapshot
            for event in self._events(project.id, current.id)
            if (snapshot := self._snapshot(event, config, principal)) is not None
        ]
        snapshots.sort(key=lambda item: (item.created_at, item.revision))
        return len(snapshots), tuple(snapshots[offset : offset + limit])

    def snapshot_at(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
        *,
        revision: int | None = None,
        at: datetime | None = None,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        if revision is None and at is None:
            raise ObjectHistoryError("either revision or at is required")
        project, current, config = self._context(project_id, object_type, primary_key, principal)
        snapshots = [
            snapshot
            for event in self._events(project.id, current.id)
            if (snapshot := self._snapshot(event, config, principal)) is not None
        ]
        snapshots.sort(key=lambda item: (item.created_at, item.revision))
        if revision is not None:
            selected = next((item for item in snapshots if item.revision == revision), None)
        else:
            selected = next(
                (item for item in reversed(snapshots) if item.created_at <= at), None  # type: ignore[operator]
            )
        if selected is None:
            raise ObjectHistoryNotFound("no snapshot matches the requested point in time")

        changes: list[dict[str, Any]] = []
        _diff_values(selected.data, current.data, "", changes)
        return {
            "snapshot": selected.to_dict(),
            "currentRevision": current.revision,
            "changes": changes,
        }

    def export(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
        *,
        format: str = "json",
    ) -> str:
        require_role(principal, MEMBER_ROLES)
        if format not in {"json", "csv"}:
            raise ObjectHistoryError("format must be json or csv")
        project, current, config = self._context(project_id, object_type, primary_key, principal)
        snapshots = [
            snapshot
            for event in self._events(project.id, current.id)
            if (snapshot := self._snapshot(event, config, principal)) is not None
        ][:_MAX_SNAPSHOTS]
        snapshots.sort(key=lambda item: (item.created_at, item.revision))
        import json

        if format == "json":
            return json.dumps(
                [item.to_dict() for item in snapshots], ensure_ascii=False, indent=2
            )
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["revision", "eventType", "actorType", "createdAt", "data"])
        for item in snapshots:
            writer.writerow(
                [
                    item.revision,
                    item.event_type,
                    item.actor_type,
                    item.created_at.isoformat(),
                    json.dumps(item.data, ensure_ascii=False),
                ]
            )
        return buffer.getvalue()
