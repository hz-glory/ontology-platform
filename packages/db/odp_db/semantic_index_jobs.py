"""Dirty-index job enqueueing for semantic embeddings (no schema migration)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.ids import uuid7
from odp_db.models import JobQueue

SEMANTIC_REINDEX_JOB = "semantic_reindex"


def enqueue_semantic_reindex(
    session: Session, project_id: uuid.UUID, object_type: str
) -> bool:
    """Queue one coalesced reindex job for a project/object type.

    Repeated writes within a short window share a single pending job: the
    worker rebuilds from the current object state, so intermediate revisions
    never need separate work. Returns ``True`` when a new job was created.
    """

    query = select(JobQueue.id).where(
        JobQueue.type == SEMANTIC_REINDEX_JOB,
        JobQueue.status == "pending",
        JobQueue.payload["projectId"].astext == str(project_id),
        JobQueue.payload["objectType"].astext == object_type,
    )
    if session.scalar(query.limit(1)) is not None:
        return False
    session.add(
        JobQueue(
            id=uuid7(),
            type=SEMANTIC_REINDEX_JOB,
            payload={"projectId": str(project_id), "objectType": object_type},
            status="pending",
            attempts=0,
            available_at=datetime.now(UTC),
        )
    )
    return True


def job_payload(payload: dict[str, Any]) -> tuple[uuid.UUID, str]:
    return uuid.UUID(str(payload["projectId"])), str(payload["objectType"])
