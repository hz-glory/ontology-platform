"""Local file attachments for object instances (media/document references)."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, OPERATOR_ROLES
from odp_core.ids import uuid7
from odp_core.settings import get_settings
from odp_db.models import AuditEvent, ObjectAttachment, ObjectRecord, Project
from odp_db.object_service import ObjectNotFound, ObjectService
from odp_db.ontology_service import ProjectNotFound

ALLOWED_TYPES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "application/pdf",
        "text/plain",
        "application/json",
        "text/csv",
    }
)


class AttachmentService:
    """Store, list, download, and delete object attachments on local disk."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _root(self) -> Path:
        return Path(get_settings().attachment_storage_dir)

    def _file_path(self, row: ObjectAttachment) -> Path:
        return (
            self._root()
            / str(row.tenant_id)
            / str(row.project_id)
            / row.storage_path
        )

    def _object(
        self, project_id: uuid.UUID, object_type: str, primary_key: str, principal: Principal
    ) -> tuple[Project, ObjectRecord]:
        project = self.session.scalar(select(Project).where(Project.id == project_id))
        if project is None:
            raise ProjectNotFound(project_id)
        view = ObjectService(self.session).get_object(
            project_id, object_type, primary_key, principal
        )
        record = self.session.scalar(
            select(ObjectRecord).where(ObjectRecord.id == view.id)
        )
        if record is None:
            raise ObjectNotFound(object_type, primary_key)
        return project, record

    def list(
        self, project_id: uuid.UUID, object_type: str, primary_key: str, principal: Principal
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        _, record = self._object(project_id, object_type, primary_key, principal)
        rows = self.session.execute(
            select(ObjectAttachment)
            .where(
                ObjectAttachment.project_id == project_id,
                ObjectAttachment.object_id == record.id,
            )
            .order_by(ObjectAttachment.created_at.desc())
        ).scalars().all()
        return [self._to_dict(row) for row in rows]

    def upload(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        filename: str,
        content_type: str,
        content: bytes,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, OPERATOR_ROLES)
        settings = get_settings()
        if len(content) > settings.attachment_max_bytes:
            raise ValueError("attachment too large")
        if content_type not in ALLOWED_TYPES:
            raise ValueError(f"unsupported attachment type: {content_type}")
        project, record = self._object(project_id, object_type, primary_key, principal)

        attachment_id = uuid7()
        storage_name = f"{attachment_id}-{filename}"
        directory = self._root() / str(project.tenant_id) / str(project.id)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / storage_name).write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()

        row = ObjectAttachment(
            id=attachment_id,
            tenant_id=project.tenant_id,
            project_id=project.id,
            object_id=record.id,
            filename=filename,
            content_type=content_type,
            size=len(content),
            sha256=digest,
            storage_path=storage_name,
            uploaded_by=principal.subject,
        )
        self.session.add(row)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="attachment.uploaded",
                resource_type="attachment",
                resource_id=str(attachment_id),
                event_metadata={
                    "objectType": object_type,
                    "primaryKey": primary_key,
                    "filename": filename,
                    "sha256": digest,
                },
            )
        )
        self.session.commit()
        return self._to_dict(row)

    def download(
        self, project_id: uuid.UUID, attachment_id: uuid.UUID, principal: Principal
    ) -> tuple[ObjectAttachment, Path]:
        require_role(principal, MEMBER_ROLES)
        row = self.session.scalar(
            select(ObjectAttachment).where(
                ObjectAttachment.id == attachment_id,
                ObjectAttachment.project_id == project_id,
            )
        )
        if row is None:
            raise ObjectNotFound("Attachment", str(attachment_id))
        path = self._file_path(row)
        if not path.is_file():
            raise ObjectNotFound("Attachment", str(attachment_id))
        return row, path

    def delete(
        self, project_id: uuid.UUID, attachment_id: uuid.UUID, principal: Principal
    ) -> None:
        require_role(principal, OPERATOR_ROLES)
        row, path = self.download(project_id, attachment_id, principal)
        path.unlink(missing_ok=True)
        self.session.delete(row)
        self.session.commit()

    @staticmethod
    def _to_dict(row: ObjectAttachment) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "filename": row.filename,
            "contentType": row.content_type,
            "size": row.size,
            "sha256": row.sha256,
            "uploadedBy": row.uploaded_by,
            "createdAt": row.created_at.isoformat(),
        }
