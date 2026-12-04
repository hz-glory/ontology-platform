"""PostgreSQL acceptance for interface index, type groups, and display values."""

from __future__ import annotations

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
from odp_db.models import InterfaceIndex, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService
from odp_db.semantic_runtime_service import SemanticRuntimeService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL semantic runtime tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    with _engine.connect() as connection:
        inspector = inspect(connection)
        if not inspector.has_table("interface_index"):
            pytest.skip("interface migration is not applied to ODP_TEST_DATABASE_URL")

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="semantic-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
    )
    pack = load_document(PACK_PATH)
    pack["spec"]["typeGroups"] = [
        {
            "apiName": "commerce",
            "displayName": "商贸域",
            "objectTypes": ["Order", "Refund"],
        }
    ]
    refund = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Refund")
    refund["properties"].append(
        {
            "apiName": "riskScore",
            "displayName": "Risk score",
            "dataType": {"type": "integer"},
            "conditionalFormatting": [{"when": "value > 50", "tone": "danger"}],
        }
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"sr-{tenant_id.hex[:10]}", name="Semantic Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"sr-{project_id.hex[:10]}",
                name="Semantic Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        ontology.import_pack(project_id, pack, None, principal)
        ontology.publish(project_id, 1, principal)
        ObjectService(session).create_object(
            project_id,
            "Refund",
            {
                "refundId": "RF-1",
                "refundNumber": "REF-1",
                "amount": {"amount": "10.00", "currency": "CNY"},
                "status": "pending",
                "reason": "damaged",
                "requestedAt": "2026-10-28T10:00:00Z",
                "orderId": "O-1",
                "riskScore": 80,
            },
            principal,
            idempotency_key="sr-refund",
        )
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )


def test_interface_index_lists_implementers(context: Context) -> None:
    with _session() as session:
        service = SemanticRuntimeService(session)
        interfaces = service.list_interfaces(context.project_id, context.principal)
        approvable = next(item for item in interfaces if item["apiName"] == "Approvable")
        assert "Refund" in approvable["implementers"]

        detail = service.get_interface(context.project_id, "Approvable", context.principal)
        assert {item["apiName"] for item in detail["properties"]} == {"status", "decidedAt"}

        implementers = service.interface_object_types(
            context.project_id, "Approvable", context.principal
        )
        assert [item["apiName"] for item in implementers] == ["Refund"]
        assert implementers[0]["properties"]

        published = OntologyService(session).get_published(context.project_id, context.principal)
        rows = session.scalars(
            select(InterfaceIndex).where(InterfaceIndex.version_id == published.id)
        ).all()
        assert [row.api_name for row in rows] == ["Approvable"]


def test_type_groups_runtime(context: Context) -> None:
    with _session() as session:
        service = SemanticRuntimeService(session)
        groups = service.list_type_groups(context.project_id, context.principal)
        assert [group["apiName"] for group in groups] == ["commerce"]
        group = service.get_type_group(context.project_id, "commerce", context.principal)
        assert group["objectTypes"] == ["Order", "Refund"]


def test_object_display_values_are_server_generated(context: Context) -> None:
    with _session() as session:
        view = ObjectService(session).get_object(
            context.project_id, "Refund", "RF-1", context.principal
        )
        assert view.display_values["riskScore"]["tone"] == "danger"
        payload = view.to_dict()
        assert payload["displayValues"]["riskScore"]["tone"] == "danger"
        assert payload["data"]["riskScore"] == 80
