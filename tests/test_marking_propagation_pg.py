"""PostgreSQL tests for declared multi-hop marking propagation."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.models import ObjectLink, ObjectRecord, Project, Tenant
from odp_db.object_service import ObjectNotFound, ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run marking propagation PostgreSQL tests",
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    owner: Principal
    viewer: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _publish(session: Session, context: Context, with_rule: bool) -> None:
    service = OntologyService(session)
    draft = service.get_draft(context.project_id, context.owner)
    pack = copy.deepcopy(draft.schema_json)
    if with_rule:
        pack["spec"]["markingPropagations"] = [
            {
                "apiName": "orderRefundMarking",
                "objectType": "Order",
                "links": ["OrderRefund", "RefundDecisionLink"],
                "maxHops": 2,
            }
        ]
    else:
        pack["spec"].pop("markingPropagations", None)
    updated = service.put_draft(context.project_id, pack, draft.revision, context.owner)
    service.publish(context.project_id, updated.revision, context.owner)


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("objects"):
            pytest.skip("object migrations are not applied")
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    owner = Principal(
        subject="propagation-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    viewer = Principal(
        subject="propagation-viewer",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"cbac-{tenant_id.hex[:12]}", name="CBAC Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"cbac-{project_id.hex[:12]}",
                name="CBAC Project",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, owner)
        service.publish(project_id, install.revision, owner)
    try:
        yield Context(tenant_id, project_id, owner, viewer)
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


def _seed(context: Context) -> None:
    with _session() as session:
        objects = ObjectService(session)
        objects.create_object(
            context.project_id,
            "Order",
            {
                "orderId": "O-PROP",
                "orderNumber": "ORD-PROP",
                "status": "submitted",
                "totalAmount": {"amount": "10.00", "currency": "CNY"},
                "createdAt": "2026-12-01T10:00:00Z",
            },
            context.owner,
            idempotency_key="prop-order",
        )
        objects.create_object(
            context.project_id,
            "Refund",
            {
                "refundId": "RF-PROP",
                "refundNumber": "REF-PROP",
                "amount": {"amount": "10.00", "currency": "CNY"},
                "status": "pending",
                "reason": "surface scratch",
                "requestedAt": "2026-12-01T10:00:00Z",
                "orderId": "O-PROP",
            },
            context.owner,
            idempotency_key="prop-refund",
        )
        objects.create_object(
            context.project_id,
            "RefundDecision",
            {
                "decisionId": "DEC-PROP",
                "decisionNumber": "DEC-PROP",
                "decision": "approved",
                "decidedAt": "2026-12-02T10:00:00Z",
                "refundId": "RF-PROP",
                "notes": "finance note",
                "_cellMarkings": {"notes": ["FINANCE"]},
            },
            context.owner,
            idempotency_key="prop-decision",
        )
        records = {
            row.primary_key: row.id
            for row in session.scalars(
                select(ObjectRecord).where(ObjectRecord.project_id == context.project_id)
            )
        }
        session.add(
            ObjectLink(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                link_type="OrderRefund",
                from_object_id=records["O-PROP"],
                to_object_id=records["RF-PROP"],
            )
        )
        session.add(
            ObjectLink(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                link_type="RefundDecisionLink",
                from_object_id=records["RF-PROP"],
                to_object_id=records["DEC-PROP"],
            )
        )
        session.commit()


def test_declared_two_hop_propagation_converges_read_exits(context: Context) -> None:
    with _session() as session:
        _publish(session, context, with_rule=True)
    _seed(context)
    with _session() as session:
        objects = ObjectService(session)
        with pytest.raises(ObjectNotFound):
            objects.get_object(context.project_id, "Order", "O-PROP", context.viewer)
        assert "O-PROP" not in [
            item.primary_key
            for item in objects.list_objects(context.project_id, "Order", context.viewer).items
        ]
        links = objects.list_links(
            context.project_id, "Order", "O-PROP", "OrderRefund", context.viewer
        )
        assert "RF-PROP" not in [item.object.primary_key for item in links.links]
        # Owner remains unaffected.
        assert (
            objects.get_object(context.project_id, "Order", "O-PROP", context.owner).primary_key
            == "O-PROP"
        )
        # AI retrieval exit converges too.
        from odp_db.embedding_service import SemanticSearchService

        with _session() as ai_session:
            semantic = SemanticSearchService(ai_session)
            semantic.reindex_object_type(context.project_id, "Order", context.owner)
            hits = semantic.search(
                context.project_id, "Order", "ORD-PROP", context.viewer, limit=10
            )
            assert "O-PROP" not in [hit.view.primary_key for hit in hits.items]


def test_undeclared_propagation_keeps_existing_behaviour(context: Context) -> None:
    with _session() as session:
        _publish(session, context, with_rule=False)
    _seed(context)
    with _session() as session:
        objects = ObjectService(session)
        assert (
            objects.get_object(context.project_id, "Order", "O-PROP", context.viewer).primary_key
            == "O-PROP"
        )
