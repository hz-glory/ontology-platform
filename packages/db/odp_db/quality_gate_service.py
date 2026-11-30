"""Quality gate service: quarantine, review, retry, and discard."""

from __future__ import annotations

import copy
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import OPERATOR_ROLES
from odp_core.ids import uuid7
from odp_core.ontology.quality_gate import QualityViolation
from odp_db.models import AuditEvent, Project, QualityQuarantine
from odp_db.ontology_service import (
    OntologyService,
    OntologyServiceError,
    ProjectNotFound,
)

QUARANTINE_PENDING = "pending"
QUARANTINE_RESOLVED = "resolved"
QUARANTINE_DISCARDED = "discarded"


class QualityQuarantineNotFound(OntologyServiceError):
    code = "QUALITY_QUARANTINE_NOT_FOUND"
    status_code = 404

    def __init__(self, quarantine_id: uuid.UUID) -> None:
        super().__init__(
            "quality quarantine record not found",
            details=[{"quarantineId": str(quarantine_id)}],
        )


class QualityQuarantineNotPending(OntologyServiceError):
    code = "QUALITY_QUARANTINE_NOT_PENDING"
    status_code = 409

    def __init__(self, quarantine_id: uuid.UUID, status: str) -> None:
        super().__init__(
            "quality quarantine record is not pending",
            details=[{"quarantineId": str(quarantine_id), "status": status}],
        )


def quarantine_payload(
    session: Session,
    project: Project,
    principal: Principal,
    *,
    object_type: str,
    data: dict[str, Any],
    violations: Sequence[QualityViolation],
    source: str,
    primary_key: str | None = None,
    commit: bool = False,
) -> QualityQuarantine:
    """Persist a rejected payload plus its violations and an audit event."""

    row = QualityQuarantine(
        id=uuid7(),
        tenant_id=project.tenant_id,
        project_id=project.id,
        object_type=object_type,
        primary_key=primary_key,
        data=copy.deepcopy(data),
        violations=[violation.to_dict() for violation in violations],
        source=source,
        status=QUARANTINE_PENDING,
        created_by=principal.subject,
    )
    session.add(row)
    session.add(
        AuditEvent(
            id=uuid7(),
            tenant_id=project.tenant_id,
            project_id=project.id,
            actor_type=principal.actor_type.value,
            actor_id=principal.actor_id,
            event_type="quality.quarantined",
            resource_type="quality_quarantine",
            resource_id=str(row.id),
            before=None,
            after={
                "objectType": object_type,
                "primaryKey": primary_key,
                "source": source,
                "violations": [violation.to_dict() for violation in violations],
            },
            event_metadata={"objectType": object_type, "source": source},
        )
    )
    if commit:
        session.commit()
    else:
        session.flush()
    return row


class QualityGateService:
    """Review quarantined payloads and retry them through the normal write path."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._ontology = OntologyService(session)

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _row(
        self, project_id: uuid.UUID, quarantine_id: uuid.UUID, principal: Principal
    ) -> QualityQuarantine:
        self._project(project_id, principal)
        row = self.session.scalar(
            select(QualityQuarantine).where(
                QualityQuarantine.id == quarantine_id,
                QualityQuarantine.project_id == project_id,
            )
        )
        if row is None:
            raise QualityQuarantineNotFound(quarantine_id)
        return row

    @staticmethod
    def _view(row: QualityQuarantine) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "projectId": str(row.project_id),
            "objectType": row.object_type,
            "primaryKey": row.primary_key,
            "data": copy.deepcopy(row.data),
            "violations": copy.deepcopy(row.violations),
            "source": row.source,
            "status": row.status,
            "createdBy": row.created_by,
            "resolutionNote": row.resolution_note,
            "createdAt": row.created_at.isoformat(),
            "resolvedAt": row.resolved_at.isoformat() if row.resolved_at else None,
        }

    def list_quarantine(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        require_role(principal, OPERATOR_ROLES)
        self._project(project_id, principal)
        statement = select(QualityQuarantine).where(
            QualityQuarantine.project_id == project_id
        )
        if status:
            statement = statement.where(QualityQuarantine.status == status)
        rows = self.session.scalars(
            statement.order_by(QualityQuarantine.created_at.desc()).limit(min(max(limit, 1), 200))
        ).all()
        return [self._view(row) for row in rows]

    def get_quarantine(
        self, project_id: uuid.UUID, quarantine_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, OPERATOR_ROLES)
        return self._view(self._row(project_id, quarantine_id, principal))

    def retry(
        self,
        project_id: uuid.UUID,
        quarantine_id: uuid.UUID,
        principal: Principal,
        *,
        note: str | None = None,
    ) -> dict[str, Any]:
        require_role(principal, OPERATOR_ROLES)
        row = self._row(project_id, quarantine_id, principal)
        if row.status != QUARANTINE_PENDING:
            raise QualityQuarantineNotPending(row.id, row.status)

        # Imported lazily to avoid a circular import at module load time.
        from odp_db.object_service import ObjectService

        objects = ObjectService(self.session)
        try:
            result = objects.create_object(
                project_id,
                row.object_type,
                copy.deepcopy(row.data),
                principal,
                idempotency_key=f"quarantine:{row.id}",
            )
        except Exception:
            # If the object already exists, treat the retry as an update.
            current = objects.get_object(project_id, row.object_type, str(row.primary_key), principal)
            result = objects.update_object(
                project_id,
                row.object_type,
                str(row.primary_key),
                copy.deepcopy(row.data),
                current.revision,
                principal,
                idempotency_key=f"quarantine:{row.id}",
            )

        row.status = QUARANTINE_RESOLVED
        row.resolution_note = note
        row.resolved_at = datetime.now(UTC)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=row.tenant_id,
                project_id=row.project_id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="quality.quarantine_retried",
                resource_type="quality_quarantine",
                resource_id=str(row.id),
                before=None,
                after={"status": QUARANTINE_RESOLVED, "objectId": str(result.id)},
                event_metadata={"objectType": row.object_type},
            )
        )
        self.session.commit()
        return {"quarantine": self._view(row), "object": result.to_dict()}

    def discard(
        self,
        project_id: uuid.UUID,
        quarantine_id: uuid.UUID,
        principal: Principal,
        *,
        note: str | None = None,
    ) -> dict[str, Any]:
        require_role(principal, OPERATOR_ROLES)
        row = self._row(project_id, quarantine_id, principal)
        if row.status != QUARANTINE_PENDING:
            raise QualityQuarantineNotPending(row.id, row.status)
        row.status = QUARANTINE_DISCARDED
        row.resolution_note = note
        row.resolved_at = datetime.now(UTC)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=row.tenant_id,
                project_id=row.project_id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="quality.quarantine_discarded",
                resource_type="quality_quarantine",
                resource_id=str(row.id),
                before=None,
                after={"status": QUARANTINE_DISCARDED},
                event_metadata={"objectType": row.object_type},
            )
        )
        self.session.commit()
        return self._view(row)
