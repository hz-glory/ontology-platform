"""Asynchronous object comments and mention notifications (D6).

Comments never mutate object data or permissions. Reads reuse the object
service so a hidden object cannot be probed through its comment thread.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, ActorType
from odp_core.ids import uuid7
from odp_db.models import (
    AuditEvent,
    Membership,
    ObjectComment,
    ObjectRecord,
    Project,
    Tenant,
    User,
)
from odp_db.notification_service import add_notification
from odp_db.object_service import ObjectNotFound, ObjectService

_MAX_BODY = 4000
_MENTION = re.compile(r"@([A-Za-z0-9_.-]+)")


class InvalidComment(ValueError):
    code = "INVALID_COMMENT"

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.details = details or []


@dataclass(frozen=True, slots=True)
class ObjectCommentView:
    id: uuid.UUID
    object_type: str
    primary_key: str
    author_id: uuid.UUID | None
    author_name: str
    body: str
    mentions: tuple[str, ...]
    created_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "objectType": self.object_type,
            "primaryKey": self.primary_key,
            "authorId": str(self.author_id) if self.author_id else None,
            "authorName": self.author_name,
            "body": self.body,
            "mentions": list(self.mentions),
            "createdAt": self.created_at.isoformat(),
        }


class ObjectCommentService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ObjectNotFound("Project", str(project_id))
        return project

    def _visible_record(
        self, project: Project, object_type: str, primary_key: str, principal: Principal
    ) -> ObjectRecord:
        ObjectService(self.session).get_object(project.id, object_type, primary_key, principal)
        record = self.session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project.id,
                ObjectRecord.object_type == object_type,
                ObjectRecord.primary_key == primary_key,
                ObjectRecord.deleted_at.is_(None),
            )
        )
        if record is None:
            raise ObjectNotFound(object_type, primary_key)
        return record

    def _mention_users(
        self, project: Project, body: str, mentions: Any
    ) -> tuple[uuid.UUID, ...]:
        wanted: list[str] = []
        if isinstance(mentions, list):
            wanted.extend(str(item) for item in mentions if isinstance(item, str))
        wanted.extend(_MENTION.findall(body))
        if not wanted:
            return ()
        rows = self.session.execute(
            select(User.id, User.email, User.display_name)
            .join(Membership, Membership.user_id == User.id)
            .where(
                Membership.tenant_id == project.tenant_id,
                Membership.status == "active",
                User.status == "active",
            )
        ).all()
        by_name: dict[str, uuid.UUID] = {}
        for user_id, email, display_name in rows:
            names = [str(user_id), str(email), str(email).split("@", 1)[0]]
            if display_name:
                names.append(str(display_name))
            for name in names:
                by_name.setdefault(name.lower(), user_id)
        found: list[uuid.UUID] = []
        unknown: list[str] = []
        for item in wanted:
            mentioned_id = by_name.get(item.lower())
            if mentioned_id is None:
                unknown.append(item)
            elif mentioned_id not in found:
                found.append(mentioned_id)
        if unknown:
            raise InvalidComment(
                "mentioned user not found in tenant",
                [{"field": "mentions", "values": unknown}],
            )
        return tuple(found)

    def list_comments(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[ObjectCommentView, ...]:
        require_role(principal, MEMBER_ROLES)
        if limit < 1 or limit > 100 or offset < 0:
            raise InvalidComment("limit must be 1..100 and offset >= 0")
        project = self._project(project_id, principal)
        record = self._visible_record(project, object_type, primary_key, principal)
        rows = self.session.scalars(
            select(ObjectComment)
            .where(
                ObjectComment.project_id == project.id,
                ObjectComment.object_id == record.id,
            )
            .order_by(ObjectComment.created_at.asc(), ObjectComment.id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
        return tuple(
            ObjectCommentView(
                id=row.id,
                object_type=row.object_type,
                primary_key=row.primary_key,
                author_id=row.author_id,
                author_name=row.author_name,
                body=row.body,
                mentions=tuple(str(item) for item in row.mentions or []),
                created_at=row.created_at,
            )
            for row in rows
        )

    def count_for_objects(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_keys: list[str],
        principal: Principal,
    ) -> dict[str, int]:
        """Comment counts for an already-authorized object list (badges)."""

        require_role(principal, MEMBER_ROLES)
        if len(primary_keys) > 200:
            raise InvalidComment("at most 200 primary keys per request")
        project = self._project(project_id, principal)
        if not primary_keys:
            return {}
        rows = self.session.execute(
            select(ObjectComment.primary_key, func.count())
            .where(
                ObjectComment.project_id == project.id,
                ObjectComment.object_type == object_type,
                ObjectComment.primary_key.in_(primary_keys),
            )
            .group_by(ObjectComment.primary_key)
        ).all()
        return {str(key): int(count) for key, count in rows}

    def create_comment(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        body: str,
        mentions: Any,
        principal: Principal,
    ) -> ObjectCommentView:
        require_role(principal, MEMBER_ROLES)
        text = (body or "").strip()
        if not text:
            raise InvalidComment("comment body is required", [{"field": "body"}])
        if len(text) > _MAX_BODY:
            raise InvalidComment(
                f"comment body exceeds {_MAX_BODY} characters",
                [{"field": "body", "maxLength": _MAX_BODY}],
            )
        project = self._project(project_id, principal)
        record = self._visible_record(project, object_type, primary_key, principal)
        mention_ids = self._mention_users(project, text, mentions)

        author = self.session.get(User, principal.actor_id) if principal.actor_id else None
        author_name = (
            author.display_name
            or author.email.split("@", 1)[0]
            if author is not None
            else principal.display_name or principal.subject
        )
        comment = ObjectComment(
            id=uuid7(),
            tenant_id=project.tenant_id,
            project_id=project.id,
            object_id=record.id,
            object_type=object_type,
            primary_key=record.primary_key,
            author_id=principal.actor_id,
            author_name=author_name,
            body=text,
            mentions=[str(item) for item in mention_ids],
        )
        self.session.add(comment)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=(
                    principal.actor_type.value
                    if isinstance(principal.actor_type, ActorType)
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type="object.comment_created",
                resource_type="object_comment",
                resource_id=str(comment.id),
                after={
                    "objectType": object_type,
                    "primaryKey": record.primary_key,
                    "mentions": [str(item) for item in mention_ids],
                },
            )
        )
        tenant = self.session.get(Tenant, project.tenant_id)
        link_path = (
            f"/w/{tenant.slug}/p/{project.slug}/objects/{object_type}/{record.primary_key}"
            if tenant is not None
            else None
        )
        for user_id in mention_ids:
            if user_id == principal.actor_id:
                continue
            add_notification(
                self.session,
                tenant_id=project.tenant_id,
                project_id=project.id,
                user_id=user_id,
                kind="comment_mention",
                title=f"{author_name} 在 {object_type} 提到了你",
                body=text[:500],
                resource_type="object_comment",
                resource_id=str(comment.id),
                link_path=link_path,
            )
        self.session.commit()
        return ObjectCommentView(
            id=comment.id,
            object_type=comment.object_type,
            primary_key=comment.primary_key,
            author_id=comment.author_id,
            author_name=comment.author_name,
            body=comment.body,
            mentions=tuple(str(item) for item in comment.mentions),
            created_at=comment.created_at,
        )
