from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, delete, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import AuthorizationError, Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.models import (
    AuditEvent,
    IdempotencyKey,
    ObjectLink,
    ObjectRecord,
    OutboxEvent,
    Project,
    Tenant,
)
from odp_db.object_service import (
    AggregateMetric,
    HumanSessionRequired,
    IdempotencyConflict,
    InvalidObjectQuery,
    ObjectAlreadyExists,
    ObjectFilter,
    ObjectNotFound,
    ObjectRestoreConflict,
    ObjectRevisionConflict,
    ObjectService,
    ObjectSort,
    ObjectValidationFailed,
)
from odp_db.ontology_service import OntologyInvalid, OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL object service tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class ProjectContext:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _engine_or_skip() -> Engine:
    assert _engine is not None
    return _engine


def _session() -> Session:
    return Session(_engine_or_skip(), expire_on_commit=False)


def _load_pack() -> dict[str, Any]:
    pack = load_document(PACK_PATH)
    assert isinstance(pack, dict)
    return pack


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )


def _require_object_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        if not inspect(connection).has_table("objects"):
            pytest.skip("object migrations are not applied to ODP_TEST_DATABASE_URL")


def _publish_template(project_id: uuid.UUID, principal: Principal) -> None:
    with _session() as session:
        service = OntologyService(session)
        install = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, install.draft.revision, principal)


@pytest.fixture()
def project_context() -> Iterator[ProjectContext]:
    _require_object_tables()

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"e2-{tenant_id.hex[:12]}",
                name="E2 Test Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"e2-{project_id.hex[:12]}",
                name="E2 Test Project",
            )
        )
        session.commit()

    principal = Principal(
        subject="e2-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    _publish_template(project_id, principal)
    try:
        yield ProjectContext(
            tenant_id=tenant_id,
            project_id=project_id,
            principal=principal,
        )
    finally:
        _cleanup_tenant(tenant_id)


def _order_data(primary_key: str = "O-1", number: str = "ORD-1001") -> dict[str, Any]:
    return {
        "orderId": primary_key,
        "orderNumber": number,
        "status": "draft",
        "totalAmount": {"amount": "120.00", "currency": "CNY"},
        "createdAt": "2026-10-28T10:00:00Z",
    }


def _supplier_data(primary_key: str = "S-1") -> dict[str, Any]:
    return {
        "supplierId": primary_key,
        "name": "Acme Supply",
        "status": "active",
        "riskTier": "low",
    }


def _refund_data(primary_key: str = "R-1") -> dict[str, Any]:
    return {
        "refundId": primary_key,
        "refundNumber": "REF-1001",
        "amount": {"amount": "50.00", "currency": "CNY"},
        "status": "pending",
        "reason": "damaged item",
        "requestedAt": "2026-10-28T10:00:00Z",
        "orderId": "O-1",
    }


def test_create_update_archive_and_audit(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        created = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="create-1",
        )
        assert created.primary_key == "O-1"
        assert created.title == "ORD-1001"
        assert created.revision == 1
        assert created.deleted_at is None

    with _session() as session:
        row = session.scalar(select(ObjectRecord).where(ObjectRecord.id == created.id))
        assert row is not None
        assert row.data["status"] == "draft"
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.event_type == "object.created",
                )
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(
                    OutboxEvent.project_id == project_context.project_id,
                    OutboxEvent.topic == "object.created",
                )
            )
            == 1
        )

    with _session() as session:
        service = ObjectService(session)
        updated = service.update_object(
            project_context.project_id,
            "Order",
            "O-1",
            {"status": "submitted"},
            1,
            project_context.principal,
            idempotency_key="update-1",
        )
        assert updated.revision == 2
        assert updated.data["status"] == "submitted"
        assert updated.data["orderNumber"] == "ORD-1001"

    with _session() as session:
        service = ObjectService(session)
        with pytest.raises(ObjectRevisionConflict) as conflict:
            service.update_object(
                project_context.project_id,
                "Order",
                "O-1",
                {"status": "cancelled"},
                1,
                project_context.principal,
                idempotency_key="update-stale",
            )
        assert conflict.value.details == [{"expectedRevision": 1, "actualRevision": 2}]

    with _session() as session:
        service = ObjectService(session)
        archived = service.archive_object(
            project_context.project_id,
            "Order",
            "O-1",
            2,
            project_context.principal,
            idempotency_key="archive-1",
        )
        assert archived.revision == 3
        assert archived.deleted_at is not None

    with _session() as session:
        service = ObjectService(session)
        with pytest.raises(ObjectNotFound):
            service.get_object(
                project_context.project_id, "Order", "O-1", project_context.principal
            )
        assert (
            service.list_objects(
                project_context.project_id, "Order", project_context.principal
            ).total
            == 0
        )

        recreated = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="create-after-archive",
        )
        assert recreated.revision == 1
        assert recreated.id != created.id

    with _session() as session:
        events = session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.project_id == project_context.project_id,
                AuditEvent.event_type.in_(["object.created", "object.updated", "object.archived"]),
            )
            .order_by(AuditEvent.created_at)
        ).all()
        assert [event.event_type for event in events] == [
            "object.created",
            "object.updated",
            "object.archived",
            "object.created",
        ]
        updated_event = events[1]
        assert updated_event.before is not None
        assert updated_event.before["data"]["status"] == "draft"
        assert updated_event.after is not None
        assert updated_event.after["data"]["status"] == "submitted"


def test_restore_archived_object_audits_and_is_idempotent(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        service = ObjectService(session)
        created = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="restore-create",
        )
        archived = service.archive_object(
            project_context.project_id,
            "Order",
            "O-1",
            created.revision,
            project_context.principal,
            idempotency_key="restore-archive",
        )

    with _session() as session:
        service = ObjectService(session)
        assert service.list_objects(
            project_context.project_id, "Order", project_context.principal
        ).total == 0
        archived_page = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            include_archived=True,
        )
        assert archived_page.total == 1
        assert archived_page.items[0].deleted_at is not None

        restored = service.restore_object(
            project_context.project_id,
            "Order",
            "O-1",
            archived.revision,
            project_context.principal,
            idempotency_key="restore-1",
        )
        assert restored.id == created.id
        assert restored.deleted_at is None
        assert restored.revision == created.revision + 2
        assert restored.data["status"] == "draft"

        replay = service.restore_object(
            project_context.project_id,
            "Order",
            "O-1",
            archived.revision,
            project_context.principal,
            idempotency_key="restore-1",
        )
        assert replay == restored

        assert (
            service.get_object(
                project_context.project_id, "Order", "O-1", project_context.principal
            ).revision
            == restored.revision
        )
        assert (
            service.list_objects(
                project_context.project_id, "Order", project_context.principal
            ).total
            == 1
        )

    with _session() as session:
        events = session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.project_id == project_context.project_id,
                AuditEvent.event_type.in_(["object.archived", "object.restored"]),
            )
            .order_by(AuditEvent.created_at)
        ).all()
        assert [event.event_type for event in events] == [
            "object.archived",
            "object.restored",
        ]
        assert events[0].after is not None
        assert events[0].after["deletedAt"] is not None
        assert events[1].before is not None
        assert events[1].before["deletedAt"] is not None
        assert events[1].after is not None
        assert events[1].after["deletedAt"] is None

        outbox = session.scalar(
            select(OutboxEvent).where(
                OutboxEvent.project_id == project_context.project_id,
                OutboxEvent.topic == "object.restored",
            )
        )
        assert outbox is not None
        assert outbox.payload["action"] == "system:restore:Order"


def test_restore_rejects_conflict_and_stale_revision(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        first = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="conflict-create",
        )
        service.archive_object(
            project_context.project_id,
            "Order",
            "O-1",
            first.revision,
            project_context.principal,
            idempotency_key="conflict-archive",
        )
        recreated = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(number="ORD-2002"),
            project_context.principal,
            idempotency_key="conflict-recreate",
        )
        assert recreated.id != first.id

    with _session() as session:
        service = ObjectService(session)
        with pytest.raises(ObjectRestoreConflict) as conflict:
            service.restore_object(
                project_context.project_id,
                "Order",
                "O-1",
                first.revision + 1,
                project_context.principal,
                idempotency_key="conflict-restore",
            )
        assert conflict.value.code == "OBJECT_RESTORE_CONFLICT"

        archived = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            include_archived=True,
        )
        archived_view = next(
            item for item in archived.items if item.id == first.id
        )
        with pytest.raises(ObjectRevisionConflict):
            service.restore_object(
                project_context.project_id,
                "Order",
                "O-1",
                archived_view.revision - 1,
                project_context.principal,
                idempotency_key="conflict-stale",
            )


def test_validation_duplicate_and_unique_properties(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        with pytest.raises(ObjectValidationFailed) as invalid:
            service.create_object(
                project_context.project_id,
                "Order",
                {"orderId": "O-1", "status": "draft"},
                project_context.principal,
                idempotency_key="invalid-1",
            )
        assert {issue.code for issue in invalid.value.issues} >= {"REQUIRED"}

        bad_enum = _order_data()
        bad_enum["status"] = "nope"
        with pytest.raises(ObjectValidationFailed) as invalid:
            service.create_object(
                project_context.project_id,
                "Order",
                bad_enum,
                project_context.principal,
                idempotency_key="invalid-2",
            )
        assert {issue.code for issue in invalid.value.issues} == {"INVALID_ENUM"}

        service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="valid-1",
        )

        with pytest.raises(ObjectAlreadyExists):
            service.create_object(
                project_context.project_id,
                "Order",
                _order_data(),
                project_context.principal,
                idempotency_key="duplicate-1",
            )

        duplicate_unique = _order_data("O-2", "ORD-1001")
        with pytest.raises(ObjectValidationFailed) as invalid:
            service.create_object(
                project_context.project_id,
                "Order",
                duplicate_unique,
                project_context.principal,
                idempotency_key="duplicate-2",
            )
        assert {issue.code for issue in invalid.value.issues} == {"DUPLICATE_VALUE"}
        assert invalid.value.issues[0].path == "data.orderNumber"


def test_idempotent_retries_do_not_duplicate_writes(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        first = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="same-create",
        )
        retry = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="same-create",
        )
        assert retry.id == first.id
        assert retry.revision == first.revision

        with pytest.raises(IdempotencyConflict):
            service.create_object(
                project_context.project_id,
                "Order",
                _order_data("O-2", "ORD-1002"),
                project_context.principal,
                idempotency_key="same-create",
            )

        first_update = service.update_object(
            project_context.project_id,
            "Order",
            "O-1",
            {"status": "submitted"},
            1,
            project_context.principal,
            idempotency_key="same-update",
        )
        assert first_update.revision == 2

    with _session() as session:
        service = ObjectService(session)
        service.update_object(
            project_context.project_id,
            "Order",
            "O-1",
            {"status": "fulfilled"},
            2,
            project_context.principal,
            idempotency_key="later-update",
        )
        replay = service.update_object(
            project_context.project_id,
            "Order",
            "O-1",
            {"status": "submitted"},
            1,
            project_context.principal,
            idempotency_key="same-update",
        )
        assert replay.revision == 2
        assert replay.data["status"] == "submitted"

    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.event_type == "object.created",
                )
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.event_type == "object.updated",
                )
            )
            == 2
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.project_id == project_context.project_id)
            )
            == 3
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(IdempotencyKey)
                .where(IdempotencyKey.project_id == project_context.project_id)
            )
            == 3
        )


def test_risk_tier_and_human_session_rules(project_context: ProjectContext) -> None:
    operator = Principal(
        subject="operator",
        actor_type=ActorType.USER,
        roles=frozenset({Role.OPERATOR}),
        tenant_id=project_context.tenant_id,
    )
    builder = Principal(
        subject="builder",
        actor_type=ActorType.USER,
        roles=frozenset({Role.BUILDER}),
        tenant_id=project_context.tenant_id,
    )
    api_key = Principal(
        subject="api-key",
        actor_type=ActorType.API_KEY,
        roles=frozenset({Role.OPERATOR}),
        tenant_id=project_context.tenant_id,
        api_key_scopes=frozenset({"write"}),
    )
    automated = Principal(
        subject="automated",
        actor_type=ActorType.SYSTEM,
        roles=frozenset({Role.OPERATOR}),
        tenant_id=project_context.tenant_id,
    )

    with _session() as session:
        service = ObjectService(session)
        with pytest.raises(AuthorizationError):
            service.create_object(
                project_context.project_id,
                "Refund",
                _refund_data(),
                operator,
                idempotency_key="operator-refund",
            )
        with pytest.raises(HumanSessionRequired):
            service.create_object(
                project_context.project_id,
                "Order",
                _order_data(),
                automated,
                idempotency_key="api-key-order",
            )

        # api keys are explicit integration credentials: operator-equivalent
        api_key_created = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            api_key,
            idempotency_key="api-key-order",
        )
        assert api_key_created.object_type == "Order"

        created = service.create_object(
            project_context.project_id,
            "Refund",
            _refund_data(),
            builder,
            idempotency_key="builder-refund",
        )
        assert created.object_type == "Refund"
        assert created.data["status"] == "pending"


def test_list_search_and_cross_tenant_isolation(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        for index in range(3):
            service.create_object(
                project_context.project_id,
                "Order",
                _order_data(f"O-{index}", f"ORD-{1000 + index}"),
                project_context.principal,
                idempotency_key=f"create-{index}",
            )

        page = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            limit=2,
            offset=0,
        )
        assert page.total == 3
        assert len(page.items) == 2

        search = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            query="ORD-1001",
        )
        assert search.total == 1
        assert search.items[0].primary_key == "O-1"

    other_tenant = uuid.uuid4()
    outsider = Principal(
        subject="outsider",
        actor_type=ActorType.USER,
        roles=frozenset({Role.OWNER}),
        tenant_id=other_tenant,
    )
    with _session() as session:
        service = ObjectService(session)
        from odp_db.ontology_service import ProjectNotFound

        with pytest.raises(ProjectNotFound):
            service.get_object(project_context.project_id, "Order", "O-0", outsider)


def test_list_filters_sort_and_invalid_filter(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        for index, status in enumerate(["draft", "submitted", "draft"]):
            data = _order_data(f"O-{index}", f"ORD-{1000 + index}")
            data["status"] = status
            service.create_object(
                project_context.project_id,
                "Order",
                data,
                project_context.principal,
                idempotency_key=f"filter-{index}",
            )

        draft = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            filters=(ObjectFilter("status", "eq", "draft"),),
            sorts=(ObjectSort("orderNumber", "asc"),),
        )
        assert draft.total == 2
        assert [item.primary_key for item in draft.items] == ["O-0", "O-2"]

        not_submitted = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            filters=(ObjectFilter("status", "neq", "submitted"),),
        )
        assert not_submitted.total == 2

        submitted = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            filters=(ObjectFilter("status", "in", "submitted,fulfilled"),),
        )
        assert submitted.total == 1
        assert submitted.items[0].primary_key == "O-1"

        contains = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            filters=(ObjectFilter("orderNumber", "contains", "1002"),),
        )
        assert contains.total == 1

        newer = service.list_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            filters=(ObjectFilter("createdAt", "gt", "2026-10-28T00:00:00Z"),),
        )
        assert newer.total == 3

        with pytest.raises(InvalidObjectQuery):
            service.list_objects(
                project_context.project_id,
                "Order",
                project_context.principal,
                filters=(ObjectFilter("doesNotExist", "eq", "x"),),
            )

        with pytest.raises(InvalidObjectQuery):
            service.list_objects(
                project_context.project_id,
                "Order",
                project_context.principal,
                filters=tuple(ObjectFilter("status", "eq", "draft") for _ in range(6)),
            )

        with pytest.raises(InvalidObjectQuery):
            service.list_objects(
                project_context.project_id,
                "Order",
                project_context.principal,
                sorts=tuple(ObjectSort("orderNumber", "asc") for _ in range(3)),
            )

        with pytest.raises(InvalidObjectQuery):
            service.list_objects(
                project_context.project_id,
                "Order",
                project_context.principal,
                filters=(ObjectFilter("createdAt", "gt", "not-a-date"),),
            )


def test_list_object_audit(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        created = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="audit-create",
        )
        service.update_object(
            project_context.project_id,
            "Order",
            "O-1",
            {"status": "submitted"},
            created.revision,
            project_context.principal,
            idempotency_key="audit-update",
        )

    with _session() as session:
        service = ObjectService(session)
        events = service.list_object_audit(
            project_context.project_id,
            "Order",
            "O-1",
            project_context.principal,
        )
        assert [event.event_type for event in events] == ["object.updated", "object.created"]
        assert events[0].before is not None
        assert events[0].after is not None
        assert events[0].event_metadata is not None
        assert events[0].event_metadata["primaryKey"] == "O-1"

        limited = service.list_object_audit(
            project_context.project_id,
            "Order",
            "O-1",
            project_context.principal,
            limit=1,
        )
        assert len(limited) == 1
        assert limited[0].event_type == "object.updated"

    with _session() as session:
        service = ObjectService(session)
        with pytest.raises(ObjectNotFound):
            service.list_object_audit(
                project_context.project_id,
                "Order",
                "missing",
                project_context.principal,
            )


def test_link_properties_update_and_read(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        order = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="linkprop-order",
        )
        supplier = service.create_object(
            project_context.project_id,
            "Supplier",
            _supplier_data(),
            project_context.principal,
            idempotency_key="linkprop-supplier",
        )

    with _session() as session:
        link = ObjectLink(
            tenant_id=project_context.tenant_id,
            project_id=project_context.project_id,
            link_type="OrderSupplier",
            from_object_id=order.id,
            to_object_id=supplier.id,
        )
        session.add(link)
        session.commit()
        link_id = link.id

    with _session() as session:
        service = ObjectService(session)
        view = service.update_link_data(
            project_context.project_id,
            link_id,
            {"allocation": 0.75},
            project_context.principal,
            idempotency_key="linkprop-update",
        )
        assert view.data["allocation"] == 0.75

        links = service.list_links(
            project_context.project_id,
            "Order",
            "O-1",
            "OrderSupplier",
            project_context.principal,
        )
        assert links.links[0].data["allocation"] == 0.75

        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == project_context.project_id,
                AuditEvent.event_type == "link.updated",
            )
        )
        assert audit is not None


def test_object_links_outgoing_and_incoming(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        order = service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="link-order",
        )
        supplier = service.create_object(
            project_context.project_id,
            "Supplier",
            _supplier_data(),
            project_context.principal,
            idempotency_key="link-supplier",
        )

    with _session() as session:
        session.add(
            ObjectLink(
                tenant_id=project_context.tenant_id,
                project_id=project_context.project_id,
                link_type="OrderSupplier",
                from_object_id=order.id,
                to_object_id=supplier.id,
            )
        )
        session.commit()

    with _session() as session:
        service = ObjectService(session)
        outgoing = service.list_links(
            project_context.project_id,
            "Order",
            "O-1",
            "OrderSupplier",
            project_context.principal,
        )
        assert outgoing.total == 1
        assert outgoing.links[0].direction == "outgoing"
        assert outgoing.links[0].object.primary_key == "S-1"

        incoming = service.list_links(
            project_context.project_id,
            "Supplier",
            "S-1",
            "OrderSupplier",
            project_context.principal,
        )
        assert incoming.total == 1
        assert incoming.links[0].direction == "incoming"
        assert incoming.links[0].object.primary_key == "O-1"

        outgoing_only = service.list_links(
            project_context.project_id,
            "Order",
            "O-1",
            "OrderSupplier",
            project_context.principal,
            direction="incoming",
        )
        assert outgoing_only.total == 0

        incoming_only = service.list_links(
            project_context.project_id,
            "Supplier",
            "S-1",
            "OrderSupplier",
            project_context.principal,
            direction="outgoing",
        )
        assert incoming_only.total == 0


def _order_object(
    project_context: ProjectContext,
    primary_key: str,
    number: str,
    *,
    deleted_at: datetime | None = None,
) -> ObjectRecord:
    return ObjectRecord(
        tenant_id=project_context.tenant_id,
        project_id=project_context.project_id,
        object_type="Order",
        primary_key=primary_key,
        title=number,
        data=_order_data(primary_key, number),
        revision=1,
        deleted_at=deleted_at,
    )


def _draft_pack(project_id: uuid.UUID, principal: Principal) -> tuple[dict[str, Any], int]:
    with _session() as session:
        draft = OntologyService(session).get_draft(project_id, principal)
        pack = copy.deepcopy(draft.schema_json)
        # These tests mutate object types; demo object views reference the
        # original properties, so drop them to keep the checks focused.
        if isinstance(pack.get("spec"), dict):
            pack["spec"].pop("objectViews", None)
        return pack, draft.revision


def test_publish_guard_counts_archived_objects(project_context: ProjectContext) -> None:
    with _session() as session:
        session.add_all(
            [
                _order_object(project_context, "O-1", "ORD-1001"),
                _order_object(
                    project_context,
                    "O-2",
                    "ORD-1002",
                    deleted_at=datetime.now(UTC),
                ),
            ]
        )
        session.commit()

    pack, revision = _draft_pack(project_context.project_id, project_context.principal)
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order["properties"] = [
        item for item in order["properties"] if item["apiName"] != "promisedDeliveryDate"
    ]

    with _session() as session:
        service = OntologyService(session)
        stored = service.put_draft(
            project_context.project_id,
            pack,
            revision,
            project_context.principal,
        )
        validation = service.validate_draft(
            project_context.project_id,
            project_context.principal,
        )
        removed = [
            issue for issue in validation.errors if issue.code == "PROPERTY_REMOVED_WITH_INSTANCES"
        ]
        assert len(removed) == 1
        assert removed[0].path == "ObjectType.Order.properties.promisedDeliveryDate"
        assert "2 object instances" in removed[0].message
        assert removed[0].stage == "data_compatibility"

        with pytest.raises(OntologyInvalid) as exc_info:
            service.publish(
                project_context.project_id,
                stored.revision,
                project_context.principal,
            )
        assert any(
            error.code == "PROPERTY_REMOVED_WITH_INSTANCES"
            for error in exc_info.value.validation.errors
        )


def test_publish_guard_allows_changes_when_type_has_no_instances(
    project_context: ProjectContext,
) -> None:
    pack, revision = _draft_pack(project_context.project_id, project_context.principal)
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order["primaryKey"] = "orderNumber"
    order["properties"] = [
        item for item in order["properties"] if item["apiName"] != "promisedDeliveryDate"
    ]

    with _session() as session:
        service = OntologyService(session)
        stored = service.put_draft(
            project_context.project_id,
            pack,
            revision,
            project_context.principal,
        )
        validation = service.validate_draft(
            project_context.project_id,
            project_context.principal,
        )
        assert validation.ok
        published = service.publish(
            project_context.project_id,
            stored.revision,
            project_context.principal,
        )
        assert published.published.version == 2


def test_publish_guard_requires_default_for_new_required_property(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        session.add(_order_object(project_context, "O-1", "ORD-1001"))
        session.commit()

    pack, revision = _draft_pack(project_context.project_id, project_context.principal)
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order["properties"].append(
        {
            "apiName": "priority",
            "displayName": "Priority",
            "dataType": {"type": "string"},
            "required": True,
        }
    )

    with _session() as session:
        service = OntologyService(session)
        stored = service.put_draft(
            project_context.project_id,
            pack,
            revision,
            project_context.principal,
        )
        with pytest.raises(OntologyInvalid) as exc_info:
            service.publish(
                project_context.project_id,
                stored.revision,
                project_context.principal,
            )
        assert any(
            error.code == "REQUIRED_PROPERTY_WITHOUT_DEFAULT"
            for error in exc_info.value.validation.errors
        )

        with_default = copy.deepcopy(stored.schema_json)
        priority = next(
            item
            for item in next(
                item for item in with_default["spec"]["objectTypes"] if item["apiName"] == "Order"
            )["properties"]
            if item["apiName"] == "priority"
        )
        priority["default"] = "normal"
        updated = service.put_draft(
            project_context.project_id,
            with_default,
            stored.revision,
            project_context.principal,
        )
        published = service.publish(
            project_context.project_id,
            updated.revision,
            project_context.principal,
        )
        assert published.published.version == 2


def test_publish_guard_blocks_link_type_removal_until_links_are_deleted(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        object_service = ObjectService(session)
        order = object_service.create_object(
            project_context.project_id,
            "Order",
            _order_data(),
            project_context.principal,
            idempotency_key="guard-order",
        )
        supplier = object_service.create_object(
            project_context.project_id,
            "Supplier",
            _supplier_data(),
            project_context.principal,
            idempotency_key="guard-supplier",
        )

    with _session() as session:
        session.add(
            ObjectLink(
                tenant_id=project_context.tenant_id,
                project_id=project_context.project_id,
                link_type="OrderSupplier",
                from_object_id=order.id,
                to_object_id=supplier.id,
            )
        )
        session.commit()

    pack, revision = _draft_pack(project_context.project_id, project_context.principal)
    pack["spec"]["linkTypes"] = [
        item for item in pack["spec"]["linkTypes"] if item["apiName"] != "OrderSupplier"
    ]

    with _session() as session:
        service = OntologyService(session)
        stored = service.put_draft(
            project_context.project_id,
            pack,
            revision,
            project_context.principal,
        )
        stored_revision = stored.revision
        validation = service.validate_draft(
            project_context.project_id,
            project_context.principal,
        )
        assert [issue.code for issue in validation.errors] == ["LINK_TYPE_HAS_INSTANCES"]
        assert validation.errors[0].path == "LinkType.OrderSupplier"

        with pytest.raises(OntologyInvalid):
            service.publish(
                project_context.project_id,
                stored_revision,
                project_context.principal,
            )

    with _session() as session:
        session.execute(
            delete(ObjectLink).where(
                ObjectLink.project_id == project_context.project_id,
                ObjectLink.link_type == "OrderSupplier",
            )
        )
        session.commit()

    with _session() as session:
        service = OntologyService(session)
        published = service.publish(
            project_context.project_id,
            stored_revision,
            project_context.principal,
        )
        assert published.published.version == 2


def test_sensitive_properties_are_masked_for_non_privileged_roles(
    project_context,
) -> None:
    with _session() as session:
        ObjectService(session).create_object(
            project_context.project_id,
            "Order",
            _order_data("O-MASK", "ORD-MASK"),
            project_context.principal,
            idempotency_key="mask-demo-1",
        )

    operator = Principal(
        subject="object-operator",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OPERATOR}),
        tenant_id=project_context.tenant_id,
        is_development=True,
    )
    with _session() as session:
        masked = ObjectService(session).get_object(
            project_context.project_id, "Order", "O-MASK", operator
        )
    assert masked.to_dict()["data"]["totalAmount"] == "••••"
    assert masked.to_dict()["data"]["orderNumber"] == "ORD-MASK"

    with _session() as session:
        raw = ObjectService(session).get_object(
            project_context.project_id, "Order", "O-MASK", project_context.principal
        )
    assert raw.data["totalAmount"] == {"amount": "120.00", "currency": "CNY"}


def test_materialized_derived_property_is_stored_and_filterable(
    project_context: ProjectContext,
) -> None:
    pid = project_context.project_id
    principal = project_context.principal
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(pid, principal)
        pack = copy.deepcopy(draft.schema_json)
        supplier = next(
            item
            for item in pack["spec"]["objectTypes"]
            if item["apiName"] == "Supplier"
        )
        supplier["properties"].append(
            {
                "apiName": "leadTimeMonths",
                "displayName": "Lead time months",
                "dataType": {"type": "double"},
                "derived": {
                    "language": "cel",
                    "expression": "leadTimeDays / 30.0",
                    "materialized": True,
                },
            }
        )
        updated = service.put_draft(pid, pack, draft.revision, principal)
        service.publish(pid, updated.revision, principal)

    data = _supplier_data("S-MAT")
    data["leadTimeDays"] = 60
    with _session() as session:
        ObjectService(session).create_object(
            pid, "Supplier", data, principal, idempotency_key="mat-derived-1"
        )
        view = ObjectService(session).get_object(pid, "Supplier", "S-MAT", principal)
        assert view.data["leadTimeMonths"] == 2.0
        page = ObjectService(session).list_objects(
            pid,
            "Supplier",
            principal,
            filters=(ObjectFilter("leadTimeMonths", "eq", "2"),),
            limit=10,
        )
        assert "S-MAT" in [item.primary_key for item in page.items]


def test_derived_link_reference_is_queryable(project_context: ProjectContext) -> None:
    pid = project_context.project_id
    principal = project_context.principal
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(pid, principal)
        pack = copy.deepcopy(draft.schema_json)
        order_type = next(
            item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order"
        )
        order_type["properties"].append(
            {
                "apiName": "supplierLeadTimeDouble",
                "displayName": "Supplier lead time doubled",
                "dataType": {"type": "double"},
                "derived": {
                    "language": "cel",
                    "expression": "supplier.leadTimeDays * 2",
                    "linkRefs": {
                        "supplier": {
                            "linkType": "OrderSupplier",
                            "direction": "outgoing",
                            "property": "leadTimeDays",
                        }
                    },
                },
            }
        )
        updated = service.put_draft(pid, pack, draft.revision, principal)
        service.publish(pid, updated.revision, principal)

        objects = ObjectService(session)
        objects.create_object(
            pid,
            "Supplier",
            {**_supplier_data("S-LR"), "leadTimeDays": 30},
            principal,
            idempotency_key="derived-link-supplier",
        )
        order_data = _order_data("O-LR")
        order_data["supplierId"] = "S-LR"
        objects.create_object(pid, "Order", order_data, principal, idempotency_key="derived-link-order")
        order_record = objects.get_object(pid, "Order", "O-LR", principal)
        supplier_record = objects.get_object(pid, "Supplier", "S-LR", principal)
        session.add(
            ObjectLink(
                tenant_id=project_context.tenant_id,
                project_id=pid,
                link_type="OrderSupplier",
                from_object_id=order_record.id,
                to_object_id=supplier_record.id,
            )
        )
        session.commit()

        view = objects.get_object(pid, "Order", "O-LR", principal)
        assert view.data["supplierLeadTimeDouble"] == 60

        page = objects.list_objects(
            pid,
            "Order",
            principal,
            filters=(ObjectFilter("supplierLeadTimeDouble", "eq", "60"),),
            limit=10,
        )
        assert "O-LR" in [item.primary_key for item in page.items]

        aggregate = objects.aggregate_objects(
            pid,
            "Order",
            principal,
            group_by=["supplierLeadTimeDouble"],
            metrics=[AggregateMetric("count")],
        )
        assert any(row.group.get("supplierLeadTimeDouble") in (60, 60.0) for row in aggregate.rows)


def test_classification_and_markings_hide_objects_and_fields(
    project_context: ProjectContext,
) -> None:
    pid = project_context.project_id
    principal = project_context.principal
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(pid, principal)
        pack = copy.deepcopy(draft.schema_json)
        order_type = next(
            item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order"
        )
        order_type["classification"] = "restricted"
        order_type["markings"] = ["FINANCE"]
        for prop in order_type["properties"]:
            if prop["apiName"] == "orderNumber":
                prop["classification"] = "confidential"
                prop["markings"] = ["LEGAL"]
        updated = service.put_draft(pid, pack, draft.revision, principal)
        service.publish(pid, updated.revision, principal)
        ObjectService(session).create_object(
            pid, "Order", _order_data(), principal, idempotency_key="markings-order-1"
        )

    viewer = Principal(
        subject="marked-viewer",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
        tenant_id=project_context.tenant_id,
        is_development=True,
    )
    cleared = Principal(
        subject="marked-cleared",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
        groups=frozenset({"clearance:restricted", "FINANCE"}),
        tenant_id=project_context.tenant_id,
        is_development=True,
    )
    with _session() as session:
        objects = ObjectService(session)
        with pytest.raises(ObjectNotFound):
            objects.get_object(pid, "Order", "O-1", viewer)
        assert objects.list_objects(pid, "Order", viewer, limit=10).items == ()
        view = objects.get_object(pid, "Order", "O-1", cleared)
        assert "orderNumber" in view.to_dict()["data"]  # masked, not removed
        assert view.to_dict()["data"]["orderNumber"] == "••••"
        audit = objects.list_object_audit(pid, "Order", "O-1", cleared)
        assert all(
            (row.before or {}).get("data", {}).get("orderNumber") != "ORD-1001"
            for row in audit
        )


def test_multi_source_view_merges_by_priority(project_context: ProjectContext) -> None:
    pid = project_context.project_id
    principal = project_context.principal
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(pid, principal)
        pack = copy.deepcopy(draft.schema_json)
        for type_name in ("CustomerCrm", "CustomerErp"):
            pack["spec"]["objectTypes"].append(
                {
                    "apiName": type_name,
                    "displayName": type_name,
                    "pluralDisplayName": f"{type_name}s",
                    "status": "active",
                    "primaryKey": "customerId",
                    "titleKey": "name",
                    "properties": [
                        {"apiName": "customerId", "displayName": "ID", "dataType": {"type": "string"}, "required": True},
                        {"apiName": "name", "displayName": "Name", "dataType": {"type": "string"}, "required": True},
                        {"apiName": "tier", "displayName": "Tier", "dataType": {"type": "string"}},
                    ],
                }
            )
        pack["spec"]["multiSourceViews"] = [
            {
                "apiName": "customerGolden",
                "displayName": "客户黄金记录",
                "objectType": "CustomerCrm",
                "matchKeys": ["name"],
                "sources": [
                    {"objectType": "CustomerCrm", "priority": 0, "sourceProperty": "sourceSystem"},
                    {"objectType": "CustomerErp", "priority": 1, "sourceProperty": "sourceSystem"},
                ],
            }
        ]
        updated = service.put_draft(pid, pack, draft.revision, principal)
        service.publish(pid, updated.revision, principal)

        objects = ObjectService(session)
        objects.create_object(
            pid,
            "CustomerCrm",
            {"customerId": "C-1", "name": "Same Customer", "tier": "gold"},
            principal,
            idempotency_key="multi-source-crm",
        )
        objects.create_object(
            pid,
            "CustomerErp",
            {"customerId": "C-2", "name": "Same Customer", "tier": "silver"},
            principal,
            idempotency_key="multi-source-erp",
        )

        from odp_db.multi_source_view_service import MultiSourceViewService

        report = MultiSourceViewService(session).records(
            pid, "customerGolden", principal, limit=10
        )
        assert len(report["items"]) == 1
        item = report["items"][0]
        assert item["data"]["tier"] == "gold"
        assert set(item["sources"]) == {"CustomerCrm", "CustomerErp"}

        write_back = MultiSourceViewService(session).write_back(
            pid, "customerGolden", principal
        )
        assert write_back["created"] + write_back["updated"] >= 1
        golden = objects.get_object(pid, "CustomerCrm", "C-1", principal)
        assert golden.data["tier"] == "gold"


def test_explorer_chart_and_comparison(project_context: ProjectContext) -> None:
    pid = project_context.project_id
    principal = project_context.principal
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(pid, principal)
        pack = copy.deepcopy(draft.schema_json)
        pack["spec"]["explorerCharts"] = [
            {
                "apiName": "ordersByStatus",
                "displayName": "订单状态分布",
                "objectType": "Order",
                "kind": "bar",
                "groupBy": "status",
                "metric": {"function": "count"},
            }
        ]
        pack["spec"]["explorerComparisons"] = [
            {
                "apiName": "orderSetDiff",
                "displayName": "订单集合比较",
                "objectType": "Order",
                "left": "status:eq:draft",
                "right": "status:eq:submitted",
                "fields": ["status"],
            }
        ]
        pack["spec"]["explorerPivots"] = [
            {
                "apiName": "orderStatusByTier",
                "displayName": "订单状态 × 等级",
                "objectType": "Order",
                "rows": "status",
                "columns": "supplierId",
                "metric": {"function": "count"},
            }
        ]
        updated = service.put_draft(pid, pack, draft.revision, principal)
        service.publish(pid, updated.revision, principal)
        objects = ObjectService(session)
        objects.create_object(
            pid, "Order", _order_data("O-CHART-1"), principal, idempotency_key="explorer-chart-1"
        )
        objects.create_object(
            pid,
            "Order",
            {**_order_data("O-CHART-2", "ORD-1002"), "status": "submitted"},
            principal,
            idempotency_key="explorer-chart-2",
        )

        from odp_db.object_explorer_service import ObjectExplorerService

        explorer = ObjectExplorerService(session)
        assert {item["apiName"] for item in explorer.list_panels(pid, principal)} == {
            "ordersByStatus",
            "orderSetDiff",
            "orderStatusByTier",
        }
        chart = explorer.chart(pid, "ordersByStatus", principal)
        assert sum(int(point["value"] or 0) for point in chart["points"]) >= 2
        comparison = explorer.compare(pid, "orderSetDiff", principal)
        assert comparison["summary"]["added"] == 1
        assert comparison["summary"]["removed"] == 1

        pivot = explorer.pivot(pid, "orderStatusByTier", principal)
        assert pivot["rows"] == "status"
        assert pivot["columns"] == "supplierId"
        assert sum(
            int(value or 0)
            for row in pivot["cells"].values()
            for value in row.values()
        ) >= 2


def test_cell_markings_and_link_propagation(project_context: ProjectContext) -> None:
    from odp_core.ontology import CELL_CLASSIFICATION_KEY, CELL_MARKINGS_KEY

    pid = project_context.project_id
    principal = project_context.principal
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(pid, principal)
        pack = copy.deepcopy(draft.schema_json)
        supplier = next(
            item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Supplier"
        )
        supplier["classification"] = "restricted"
        order_type = next(
            item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order"
        )
        order_type["properties"].append(
            {
                "apiName": "supplierLeadTime",
                "displayName": "Supplier lead time",
                "dataType": {"type": "double"},
                "derived": {
                    "language": "cel",
                    "aggregate": {
                        "linkType": "OrderSupplier",
                        "direction": "outgoing",
                        "function": "avg",
                        "property": "leadTimeDays",
                    },
                },
            }
        )
        updated = service.put_draft(pid, pack, draft.revision, principal)
        service.publish(pid, updated.revision, principal)

        objects = ObjectService(session)
        objects.create_object(
            pid,
            "Supplier",
            {**_supplier_data("S-PRIV"), "leadTimeDays": 30},
            principal,
            idempotency_key="cbac-supplier-1",
        )
        order_data = _order_data("O-CBAC")
        order_data["supplierId"] = "S-PRIV"
        order_data[CELL_MARKINGS_KEY] = {"orderNumber": ["FINANCE"]}
        order_data[CELL_CLASSIFICATION_KEY] = {"status": "confidential"}
        objects.create_object(
            pid, "Order", order_data, principal, idempotency_key="cbac-order-1"
        )
        order_obj = objects.get_object(pid, "Order", "O-CBAC", principal)
        supplier_obj = objects.get_object(pid, "Supplier", "S-PRIV", principal)
        session.add(
            ObjectLink(
                tenant_id=project_context.tenant_id,
                project_id=pid,
                link_type="OrderSupplier",
                from_object_id=order_obj.id,
                to_object_id=supplier_obj.id,
            )
        )
        session.commit()

        viewer = Principal(
            subject="cbac-viewer",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.VIEWER}),
            tenant_id=project_context.tenant_id,
            is_development=True,
        )
        view = objects.get_object(pid, "Order", "O-CBAC", viewer)
        data = view.to_dict()["data"]
        # schema-level cell fields are masked via object service reserved keys
        assert "O-CBAC" in data["orderId"]
        assert view.data["orderNumber"] == "••••"
        assert view.data["status"] == "••••"

        links = objects.list_links(pid, "Order", "O-CBAC", "OrderSupplier", viewer)
        assert all(item.object.primary_key != "S-PRIV" for item in links.links)
        owner_links = objects.list_links(pid, "Order", "O-CBAC", "OrderSupplier", principal)
        assert any(item.object.primary_key == "S-PRIV" for item in owner_links.links)

        owner_view = objects.get_object(pid, "Order", "O-CBAC", principal)
        assert owner_view.data["supplierLeadTime"] == 30
        viewer_view = objects.get_object(pid, "Order", "O-CBAC", viewer)
        assert viewer_view.data["supplierLeadTime"] is None
