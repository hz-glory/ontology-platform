"""Tenant-level audit center: filtered listing, facets, and CSV export."""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role_or_grant_scope
from odp_core.enums import GrantScope, Role
from odp_db.models import AuditEvent
from odp_db.tenant_service import TenantNotFound

# Tenant-wide audit includes administrative events; keep it to governance
# roles plus the read-only auditor. FDE support grants may carry audit:read.
AUDIT_READ_ROLES: frozenset[Role] = frozenset({Role.OWNER, Role.ADMIN, Role.AUDITOR})

FACET_LIMIT = 25
EXPORT_BATCH = 500
CSV_COLUMNS = (
    "id",
    "created_at",
    "event_type",
    "actor_type",
    "actor_id",
    "resource_type",
    "resource_id",
    "project_id",
    "grant_id",
    "ip",
    "user_agent",
    "before",
    "after",
    "metadata",
)


@dataclass(frozen=True, slots=True)
class AuditFilters:
    from_at: datetime | None = None
    to_at: datetime | None = None
    event_type: str | None = None
    actor_type: str | None = None
    actor_id: uuid.UUID | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    project_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class AuditEventView:
    id: uuid.UUID
    project_id: uuid.UUID | None
    actor_type: str
    actor_id: uuid.UUID | None
    event_type: str
    resource_type: str
    resource_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    event_metadata: dict[str, Any] | None
    grant_id: uuid.UUID | None
    ip: str | None
    user_agent: str | None
    created_at: datetime

    @classmethod
    def from_record(cls, record: AuditEvent) -> AuditEventView:
        return cls(
            id=record.id,
            project_id=record.project_id,
            actor_type=record.actor_type,
            actor_id=record.actor_id,
            event_type=record.event_type,
            resource_type=record.resource_type,
            resource_id=record.resource_id,
            before=record.before,
            after=record.after,
            event_metadata=record.event_metadata,
            grant_id=record.grant_id,
            ip=record.ip,
            user_agent=record.user_agent,
            created_at=record.created_at,
        )


@dataclass(frozen=True, slots=True)
class AuditFacetValue:
    value: str
    count: int


@dataclass(frozen=True, slots=True)
class AuditFacets:
    event_types: tuple[AuditFacetValue, ...]
    actor_types: tuple[AuditFacetValue, ...]
    resource_types: tuple[AuditFacetValue, ...]


@dataclass(frozen=True, slots=True)
class AuditEventPage:
    items: tuple[AuditEventView, ...]
    total: int
    limit: int
    offset: int
    facets: AuditFacets


class AuditService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # -- reads -----------------------------------------------------------------

    def list_events(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        filters: AuditFilters,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> AuditEventPage:
        self._authorize(tenant_id, principal)
        if limit < 1 or limit > 200:
            raise ValueError("limit must be between 1 and 200")
        if offset < 0:
            raise ValueError("offset must be non-negative")

        conditions = self._conditions(tenant_id, filters)
        total = self.session.scalar(
            select(func.count()).select_from(AuditEvent).where(*conditions)
        )
        rows = self.session.scalars(
            self._statement(conditions).limit(limit).offset(offset)
        ).all()
        return AuditEventPage(
            items=tuple(AuditEventView.from_record(row) for row in rows),
            total=int(total or 0),
            limit=limit,
            offset=offset,
            facets=AuditFacets(
                event_types=self._facet(tenant_id, filters, "event_type"),
                actor_types=self._facet(tenant_id, filters, "actor_type"),
                resource_types=self._facet(tenant_id, filters, "resource_type"),
            ),
        )

    def iter_export(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        filters: AuditFilters,
    ) -> Iterator[str]:
        """Return a CSV stream with the same filters as the list endpoint.

        Authorization runs eagerly (not inside the generator) so the router can
        still answer 403/404 before the streaming response starts.
        """

        self._authorize(tenant_id, principal)
        statement = self._statement(self._conditions(tenant_id, filters)).execution_options(
            yield_per=EXPORT_BATCH
        )
        return self._export_rows(statement)

    def _export_rows(self, statement: Select[Any]) -> Iterator[str]:
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)

        event: AuditEvent
        for event in self.session.execute(statement).scalars():
            writer.writerow(
                (
                    str(event.id),
                    _isoformat(event.created_at),
                    event.event_type,
                    event.actor_type,
                    str(event.actor_id) if event.actor_id else "",
                    event.resource_type,
                    event.resource_id or "",
                    str(event.project_id) if event.project_id else "",
                    str(event.grant_id) if event.grant_id else "",
                    event.ip or "",
                    event.user_agent or "",
                    _json(event.before),
                    _json(event.after),
                    _json(event.event_metadata),
                )
            )
            if buffer.tell() >= 64 * 1024:
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)

        remaining = buffer.getvalue()
        if remaining:
            yield remaining

    # -- internals -------------------------------------------------------------

    def _authorize(self, tenant_id: uuid.UUID, principal: Principal) -> None:
        if not principal.is_development and principal.tenant_id != tenant_id:
            raise TenantNotFound("tenant not found")
        require_role_or_grant_scope(
            principal,
            AUDIT_READ_ROLES,
            GrantScope.AUDIT_READ.value,
        )

    def _conditions(
        self,
        tenant_id: uuid.UUID,
        filters: AuditFilters,
        *,
        skip: str | None = None,
    ) -> list[Any]:
        conditions: list[Any] = [AuditEvent.tenant_id == tenant_id]
        if filters.from_at is not None:
            conditions.append(AuditEvent.created_at >= _to_utc(filters.from_at))
        if filters.to_at is not None:
            conditions.append(AuditEvent.created_at <= _to_utc(filters.to_at))
        if filters.event_type and skip != "event_type":
            value = filters.event_type.strip()
            if value.endswith("*"):
                prefix = _escape_like(value.rstrip("*"))
                conditions.append(AuditEvent.event_type.like(f"{prefix}%", escape="\\"))
            else:
                conditions.append(AuditEvent.event_type == value)
        if filters.actor_type and skip != "actor_type":
            conditions.append(AuditEvent.actor_type == filters.actor_type)
        if filters.actor_id is not None:
            conditions.append(AuditEvent.actor_id == filters.actor_id)
        if filters.resource_type and skip != "resource_type":
            conditions.append(AuditEvent.resource_type == filters.resource_type)
        if filters.resource_id:
            conditions.append(AuditEvent.resource_id == filters.resource_id)
        if filters.project_id is not None:
            conditions.append(AuditEvent.project_id == filters.project_id)
        return conditions

    def _statement(self, conditions: list[Any]) -> Select[Any]:
        return (
            select(AuditEvent)
            .where(*conditions)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        )

    def _facet(
        self,
        tenant_id: uuid.UUID,
        filters: AuditFilters,
        column: Literal["event_type", "actor_type", "resource_type"],
    ) -> tuple[AuditFacetValue, ...]:
        target = getattr(AuditEvent, column)
        rows = self.session.execute(
            select(target, func.count())
            .where(*self._conditions(tenant_id, filters, skip=column))
            .group_by(target)
            .order_by(func.count().desc(), target.asc())
            .limit(FACET_LIMIT)
        ).all()
        return tuple(
            AuditFacetValue(value=str(value), count=cast(int, count))
            for value, count in rows
            if value is not None
        )


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _isoformat(value: datetime) -> str:
    return _to_utc(value).isoformat()


def _json(value: dict[str, Any] | None) -> str:
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
