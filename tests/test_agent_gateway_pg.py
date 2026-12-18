"""PostgreSQL tests for the governed external agent gateway (E6)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.agent_gateway_service import AgentGatewayService, GatewayForbidden, GatewayUnauthorized
from odp_db.models import Project, Tenant
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run gateway PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="gateway-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"gateway-{tenant_id.hex[:12]}", name="Gateway Tenant"))
        session.flush()
        session.add(Project(id=project_id, tenant_id=tenant_id, slug="demo", name="Demo"))
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, principal)
        service.publish(project_id, install.revision, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_register_invoke_and_usage(context: Context) -> None:
    with _session() as session:
        service = AgentGatewayService(session)
        client = service.register(
            context.project_id,
            "external-analyst",
            ["list_object_types", "semantic_search"],
            context.principal,
        )
        client_id = uuid.UUID(client["clientId"])
        with pytest.raises(GatewayUnauthorized):
            service.invoke(context.project_id, client_id, "wrong-secret", "list_object_types", {})
        with pytest.raises(GatewayForbidden):
            service.invoke(
                context.project_id, client_id, client["secret"], "create_object", {}
            )
        result = service.invoke(
            context.project_id, client_id, client["secret"], "list_object_types", {}
        )
        assert result["objectTypes"]

        listed = service.list_clients(context.project_id, context.principal)
        entry = next(item for item in listed if item["clientId"] == str(client_id))
        assert entry["calls"] == 1
        assert entry["byTool"]["list_object_types"] == 1
        assert entry["lastUsedAt"]
