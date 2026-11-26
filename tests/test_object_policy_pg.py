"""PostgreSQL acceptance for object-level row policies (R4-2)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectNotFound, ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL object policy tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="policy-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"policy-{tenant_id.hex[:10]}", name="Policy Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"policy-{project_id.hex[:10]}",
                name="Policy Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        pack = copy.deepcopy(installed.draft.schema_json)
        pack["spec"]["objectPolicies"] = [
            {
                "apiName": "draftOrders",
                "displayName": "只看草稿订单",
                "objectType": "Order",
                "roles": ["owner"],
                "condition": {"property": "status", "operator": "eq", "value": "draft"},
            }
        ]
        draft = service.put_draft(project_id, pack, installed.draft.revision, principal)
        service.publish(project_id, draft.revision, principal)
        objects = ObjectService(session)
        for primary_key, status in (("O-VISIBLE", "draft"), ("O-HIDDEN", "cancelled")):
            objects.create_object(
                project_id,
                "Order",
                {
                    "orderId": primary_key,
                    "orderNumber": primary_key,
                    "status": status,
                    "totalAmount": {"amount": "1.00", "currency": "CNY"},
                    "createdAt": "2026-01-01T00:00:00Z",
                },
                principal,
                idempotency_key=f"policy-{primary_key}",
            )
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_object_policy_filters_list_and_detail(context: Context) -> None:
    with _session() as session:
        service = ObjectService(session)
        page = service.list_objects(context.project_id, "Order", context.principal)
        assert [item.primary_key for item in page.items] == ["O-VISIBLE"]
        assert page.total == 1

        with pytest.raises(ObjectNotFound):
            service.get_object(context.project_id, "Order", "O-HIDDEN", context.principal)
