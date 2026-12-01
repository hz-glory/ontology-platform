"""Document chunking and retrieval over uploaded attachments.

This is deliberately offline-safe: text-like attachments are decoded, split
into overlapping character windows and embedded with the configured embedding
provider.  Real OCR/VLM extraction is not available without an external model,
so binary formats (PDF/images) are rejected with a stable error instead of
silently producing empty chunks.
"""

from __future__ import annotations

import contextlib
import json
import math
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import BUILDER_ROLES, MEMBER_ROLES
from odp_db.attachment_service import AttachmentService
from odp_db.embedding_service import (
    build_embedding_provider,
    embedding_settings_from_env,
)
from odp_db.models import DocumentChunk, ObjectAttachment, Project
from odp_db.ontology_service import OntologyServiceError, ProjectNotFound

_TEXT_TYPES = frozenset({"text/plain", "text/csv", "application/json"})
_DEFAULT_CHUNK_SIZE = 900
_DEFAULT_OVERLAP = 120
_MAX_CHUNKS = 2000


class DocumentIntelligenceError(OntologyServiceError):
    code = "DOCUMENT_INTELLIGENCE_ERROR"
    status_code = 400

    def __init__(self, message: str, *, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message, details=details)


class DocumentExtractionUnsupported(DocumentIntelligenceError):
    code = "DOCUMENT_EXTRACTION_UNSUPPORTED"
    status_code = 422


class DocumentChunkNotFound(DocumentIntelligenceError):
    code = "DOCUMENT_NOT_INDEXED"
    status_code = 404


def split_text(text: str, *, chunk_size: int, overlap: int) -> list[tuple[int, int, str]]:
    """Return ``(char_start, char_end, text)`` windows with overlap."""

    size = max(64, min(chunk_size, 8000))
    step = max(1, size - max(0, min(overlap, size // 2)))
    chunks: list[tuple[int, int, str]] = []
    for start in range(0, len(text), step):
        end = min(len(text), start + size)
        piece = text[start:end].strip()
        if piece:
            chunks.append((start, end, text[start:end]))
        if end >= len(text):
            break
    return chunks[:_MAX_CHUNKS]


class DocumentIntelligenceService:
    """Index attachment text into chunks and answer retrieval queries."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._attachments = AttachmentService(session)

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def index_attachment(
        self,
        project_id: uuid.UUID,
        attachment_id: uuid.UUID,
        principal: Principal,
        *,
        chunk_size: int = _DEFAULT_CHUNK_SIZE,
        overlap: int = _DEFAULT_OVERLAP,
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        project = self._project(project_id, principal)
        row, path = self._attachments.download(project_id, attachment_id, principal)
        if row.content_type not in _TEXT_TYPES:
            raise DocumentExtractionUnsupported(
                "only text/csv/json attachments can be indexed without OCR",
                details=[{"contentType": row.content_type}],
            )
        try:
            raw = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentExtractionUnsupported(
                "attachment is not valid UTF-8 text", details=[{"filename": row.filename}]
            ) from exc
        if not raw.strip():
            raise DocumentExtractionUnsupported(
                "attachment is empty", details=[{"filename": row.filename}]
            )
        if row.content_type == "application/json":
            with contextlib.suppress(json.JSONDecodeError):
                raw = json.dumps(json.loads(raw), ensure_ascii=False, indent=2)

        settings = embedding_settings_from_env()
        provider = build_embedding_provider(settings)
        windows = split_text(raw, chunk_size=chunk_size, overlap=overlap)
        vectors = provider.embed([piece for _, _, piece in windows])

        self.session.query(DocumentChunk).filter(
            DocumentChunk.attachment_id == attachment_id
        ).delete()
        for index, ((start, end, piece), vector) in enumerate(zip(windows, vectors, strict=True)):
            self.session.add(
                DocumentChunk(
                    id=uuid.uuid4(),
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    attachment_id=attachment_id,
                    object_id=row.object_id,
                    chunk_index=index,
                    source_text=piece,
                    provider=provider.name,
                    model=provider.model,
                    dimensions=len(vector),
                    embedding=[float(value) for value in vector],
                    char_start=start,
                    char_end=end,
                )
            )
        self.session.commit()
        return {
            "attachmentId": str(attachment_id),
            "filename": row.filename,
            "chunks": len(windows),
            "provider": provider.name,
            "model": provider.model,
            "dimensions": settings.dimensions or len(vectors[0]),
        }

    def list_indexed(
        self, project_id: uuid.UUID, principal: Principal, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        rows = self.session.scalars(
            select(DocumentChunk.attachment_id)
            .where(DocumentChunk.project_id == project_id)
            .distinct()
            .limit(min(max(limit, 1), 200))
        ).all()
        if not rows:
            return []
        attachments = {
            item.id: item
            for item in self.session.scalars(
                select(ObjectAttachment).where(ObjectAttachment.id.in_(rows))
            ).all()
        }
        return [
            {
                "attachmentId": str(attachment_id),
                "filename": attachments[attachment_id].filename
                if attachment_id in attachments
                else None,
            }
            for attachment_id in rows
        ]

    def search(
        self,
        project_id: uuid.UUID,
        query: str,
        principal: Principal,
        *,
        limit: int = 10,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        query = (query or "").strip()
        if not query:
            raise DocumentIntelligenceError("query must not be empty")
        bounded = max(1, min(limit, 50))
        settings = embedding_settings_from_env()
        provider = build_embedding_provider(settings)
        vector = provider.embed([query])[0]

        rows = self.session.scalars(
            select(DocumentChunk)
            .where(
                DocumentChunk.project_id == project_id,
                DocumentChunk.provider == provider.name,
                DocumentChunk.model == provider.model,
            )
            .order_by(DocumentChunk.created_at.desc())
            .limit(5000)
        ).all()
        if not rows:
            raise DocumentChunkNotFound("no indexed document chunks in this project")

        scored: list[tuple[float, DocumentChunk]] = []
        for row in rows:
            if len(row.embedding) != len(vector):
                continue
            score = sum(left * right for left, right in zip(row.embedding, vector, strict=True))
            if not math.isfinite(score):
                continue
            scored.append((score, row))
        scored.sort(key=lambda item: item[0], reverse=True)

        attachment_ids = {row.attachment_id for _, row in scored[:bounded]}
        attachments = {
            item.id: item
            for item in self.session.scalars(
                select(ObjectAttachment).where(ObjectAttachment.id.in_(attachment_ids))
            ).all()
        }
        items = []
        for score, row in scored[:bounded]:
            attachment = attachments.get(row.attachment_id)
            items.append(
                {
                    "score": round(score, 6),
                    "chunkIndex": row.chunk_index,
                    "text": row.source_text,
                    "charStart": row.char_start,
                    "charEnd": row.char_end,
                    "attachmentId": str(row.attachment_id),
                    "filename": attachment.filename if attachment else None,
                    "objectId": str(row.object_id) if row.object_id else None,
                }
            )
        return {
            "query": query,
            "provider": provider.name,
            "model": provider.model,
            "indexed": len(rows),
            "items": items,
        }
