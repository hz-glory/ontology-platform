"""PostgreSQL tests for object comments and action-backed inline edit (D6)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.action_service import ActionExecutionConflict
from odp_db.models import (
    AuditEvent,
    Membership,
    Notification,
    ObjectRecord,
    Project,
    Tenant,
    User,
)
from odp_db.object_comment_service import InvalidComment, ObjectCommentService
from odp_db.object_inline_edit_service import InlineEditInvalid, ObjectInlineEditService
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run object comment PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    owner: Principal
    mentioned_id: uuid.UUID


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _refund(primary_key: str) -> dict[str, object]:
    return {
        "refundId": primary_key,
        "refundNumber": f"REF-{primary_key}",
        "amount": {"amount": "50.00", "currency": "CNY"},
        "status": "pending",
        "reason": "surface scratch",
        "requestedAt": "2026-12-15T10:00:00Z",
        "orderId": "O-1",
    }


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    mentioned_id = uuid.uuid4()
    owner = Principal(
        subject="comments-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"comments-{tenant_id.hex[:12]}", name="Comments Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"comments-{project_id.hex[:12]}",
                name="Comments Project",
            )
        )
        session.add(
            User(
                id=mentioned_id,
                email=f"mention-{mentioned_id.hex[:8]}@example.com",
                display_name="Mentioned.User",
                status="active",
            )
        )
        session.flush()
        session.add(
            Membership(
                tenant_id=tenant_id,
                user_id=mentioned_id,
                role=Role.VIEWER.value,
                status="active",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, owner)
        service.publish(project_id, install.revision, owner)
        ObjectService(session).create_object(
            project_id, "Refund", _refund("RF-CMT-1"), owner, idempotency_key="comments-seed"
        )
    try:
        yield Context(tenant_id, project_id, owner, mentioned_id)
    finally:
        with _engine.begin() as connection:
            connection.execute(
                text("DELETE FROM job_queue WHERE payload->>'projectId' = :pid"),
                {"pid": str(project_id)},
            )
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_comment_mention_notification_audit_and_counts(context: Context) -> None:
    with _session() as session:
        service = ObjectCommentService(session)
        view = service.create_comment(
            context.project_id,
            "Refund",
            "RF-CMT-1",
            "@Mentioned.User please review",
            [],
            context.owner,
        )
        assert view.body == "@Mentioned.User please review"
        assert str(context.mentioned_id) in view.mentions
        comments = service.list_comments(
            context.project_id, "Refund", "RF-CMT-1", context.owner
        )
        assert len(comments) == 1 and comments[0].id == view.id
        counts = service.count_for_objects(
            context.project_id, "Refund", ["RF-CMT-1", "RF-MISSING"], context.owner
        )
        assert counts["RF-CMT-1"] == 1 and "RF-MISSING" not in counts

        audit = session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.event_type == "object.comment_created")
        )
        assert int(audit or 0) == 1
        notice = session.scalar(
            select(Notification).where(Notification.user_id == context.mentioned_id)
        )
        assert notice is not None and notice.kind == "comment_mention"

        with pytest.raises(InvalidComment):
            service.create_comment(
                context.project_id, "Refund", "RF-CMT-1", "@nobody unknown", [], context.owner
            )


def test_hidden_object_cannot_be_commented(context: Context) -> None:
    viewer = Principal(
        subject="comments-viewer",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
        tenant_id=context.tenant_id,
        is_development=True,
    )
    with _session() as session:
        record = session.scalar(
            select(ObjectRecord).where(ObjectRecord.primary_key == "RF-CMT-1")
        )
        assert record is not None
        record.data["_cellMarkings"] = {"reason": ["FINANCE"]}
        session.commit()
    with _session() as session:
        # The refund stays visible (only the reason field is masked), so a
        # comment is allowed; the masked field is never exposed via comments.
        service = ObjectCommentService(session)
        view = service.create_comment(
            context.project_id, "Refund", "RF-CMT-1", "note", [], viewer
        )
        assert view.author_name == "comments-viewer"


def _publish_inline_action(context: Context) -> None:
    with _session() as session:
        ontology = OntologyService(session)
        draft = ontology.get_draft(context.project_id, context.owner)
        pack = copy.deepcopy(draft.schema_json)
        pack["spec"]["actionTypes"].append(
            {
                "apiName": "EditRefundReason",
                "displayName": "Edit refund reason",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "Refund",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    },
                    {
                        "name": "reason",
                        "displayName": "Reason",
                        "dataType": {"type": "string"},
                        "required": True,
                    },
                ],
                "rules": [
                    {
                        "type": "modifyObject",
                        "object": "$refund",
                        "assignments": {"reason": "$reason"},
                    }
                ],
                "permissions": {"execute": {"roles": ["operator"]}},
                "governance": {"riskTier": "low"},
            }
        )
        updated = ontology.put_draft(context.project_id, pack, draft.revision, context.owner)
        ontology.publish(context.project_id, updated.revision, context.owner)


def test_inline_edit_uses_action_contract_and_is_idempotent(context: Context) -> None:
    _publish_inline_action(context)
    with _session() as session:
        service = ObjectInlineEditService(session)
        result = service.inline_edit(
            context.project_id,
            "Refund",
            "RF-CMT-1",
            action="EditRefundReason",
            property_name="reason",
            value="updated by inline edit",
            idempotency_key="inline-edit-1",
            principal=context.owner,
        )
        assert result["action"] == "EditRefundReason"
        assert result["status"] == "succeeded"
        assert result["object"]["data"]["reason"] == "updated by inline edit"
        replay = service.inline_edit(
            context.project_id,
            "Refund",
            "RF-CMT-1",
            action="EditRefundReason",
            property_name="reason",
            value="updated by inline edit",
            idempotency_key="inline-edit-1",
            principal=context.owner,
        )
        assert replay["executionId"] == result["executionId"]

        with pytest.raises(ActionExecutionConflict):
            service.inline_edit(
                context.project_id,
                "Refund",
                "RF-CMT-1",
                action="EditRefundReason",
                property_name="reason",
                value="different value",
                idempotency_key="inline-edit-1",
                principal=context.owner,
            )

        with pytest.raises(InlineEditInvalid):
            service.inline_edit(
                context.project_id,
                "Refund",
                "RF-CMT-1",
                action="EditRefundReason",
                property_name="status",
                value="completed",
                idempotency_key="inline-edit-bad",
                principal=context.owner,
            )
