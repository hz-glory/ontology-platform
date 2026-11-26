"""PostgreSQL acceptance for publish-time impact analysis (R4-1)."""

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
from odp_db.impact_service import ImpactService
from odp_db.models import Project, Tenant
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL impact tests",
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
        subject="impact-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"impact-{tenant_id.hex[:10]}", name="Impact Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"impact-{project_id.hex[:10]}",
                name="Impact Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, installed.draft.revision, principal)

        draft = service.get_draft(project_id, principal)
        pack = copy.deepcopy(draft.schema_json)
        order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
        order["properties"] = [
            item
            for item in order["properties"]
            if item["apiName"] != "promisedDeliveryDate"
        ]
        pack["spec"]["automations"] = [
            {
                "apiName": "lateOrderWatch",
                "displayName": "逾期订单监控",
                "objectType": "Order",
                "condition": {
                    "kind": "threshold",
                    "property": "promisedDeliveryDate",
                    "operator": "lt",
                    "value": "2026-01-01",
                },
                "effects": [{"type": "action", "action": "ApproveRefund", "parameters": {}}],
            }
        ]
        service.put_draft(project_id, pack, draft.revision, principal)
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_impact_reports_downstream_references(context: Context) -> None:
    with _session() as session:
        report = ImpactService(session).analyze(context.project_id, context.principal)

    assert "promisedDeliveryDate" in report["objectTypes"]["Order"]
    assert any(item.get("columns") == ["promisedDeliveryDate"] for item in report["affected"]["views"])
    assert any(item.get("property") == "promisedDeliveryDate" for item in report["affected"]["automations"])
