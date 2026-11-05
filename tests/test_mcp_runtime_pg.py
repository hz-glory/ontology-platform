"""PostgreSQL integration tests for the MCP read-only runtime."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.mcp_runtime import McpRuntime, McpToolFailure, ScopedMcpRuntime
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService, ProjectNotFound

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the MCP PostgreSQL tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _engine_or_skip() -> Engine:
    assert _engine is not None
    return _engine


def _session() -> Session:
    return Session(_engine_or_skip(), expire_on_commit=False)


def _cleanup(tenant_id: uuid.UUID) -> None:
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


def _require_tables() -> None:
    with _engine_or_skip().connect() as connection:
        if not inspect(connection).has_table("object_types_index"):
            pytest.skip("ontology migrations are not applied to ODP_TEST_DATABASE_URL")


def _order_data(primary_key: str, number: str) -> dict[str, Any]:
    return {
        "orderId": primary_key,
        "orderNumber": number,
        "status": "draft",
        "totalAmount": {"amount": "120.00", "currency": "CNY"},
        "createdAt": "2026-10-28T10:00:00Z",
    }


@pytest.fixture()
def context() -> Iterator[Context]:
    _require_tables()
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"mcp-{tenant_id.hex[:12]}",
                name="MCP Test Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"mcp-{project_id.hex[:12]}",
                name="MCP Test Project",
            )
        )
        session.commit()

    principal = Principal(
        subject="mcp-integration-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        service = OntologyService(session)
        pack = load_document(PACK_PATH)
        install = service.import_pack(project_id, pack, None, principal)
        service.publish(project_id, install.revision, principal)

    try:
        yield Context(tenant_id=tenant_id, project_id=project_id, principal=principal)
    finally:
        _cleanup(tenant_id)


def test_catalog_uses_published_retail_ontology(context: Context) -> None:
    with _session() as session:
        tools = McpRuntime(session).list_tools(context.project_id, context.principal)

    names = [tool.name for tool in tools]
    assert names == [
        "list_object_types",
        "describe_object_type",
        "query_objects",
        "get_object",
        "list_links",
        "list_actions",
        "describe_action",
        "get_action_execution",
        "list_audit_events",
    ]
    query = next(tool for tool in tools if tool.name == "query_objects")
    assert "Order" in query.description
    assert "Supplier" in query.description


def test_read_tools_execute_against_real_objects(context: Context) -> None:
    with _session() as session:
        ObjectService(session).create_object(
            context.project_id,
            "Order",
            _order_data("O-1", "ORD-1001"),
            context.principal,
            idempotency_key="mcp-create-1",
        )

    with _session() as session:
        runtime = McpRuntime(session)
        queried = runtime.call_tool(
            context.project_id,
            "query_objects",
            {
                "objectType": "Order",
                "query": "ORD-1001",
                "filters": [{"property": "status", "operator": "eq", "value": "draft"}],
                "limit": 10,
            },
            context.principal,
        )
        fetched = runtime.call_tool(
            context.project_id,
            "get_object",
            {"objectType": "Order", "primaryKey": "O-1"},
            context.principal,
        )
        described = runtime.call_tool(
            context.project_id,
            "describe_object_type",
            {"objectType": "Order"},
            context.principal,
        )
        actions = runtime.call_tool(
            context.project_id,
            "list_actions",
            {},
            context.principal,
        )
        audit = runtime.call_tool(
            context.project_id,
            "list_audit_events",
            {"objectType": "Order", "primaryKey": "O-1"},
            context.principal,
        )

    assert queried["total"] == 1
    assert queried["items"][0]["primaryKey"] == "O-1"
    assert fetched["object"]["title"] == "ORD-1001"
    assert described["primaryKey"] == "orderId"
    assert described["titleKey"] == "orderNumber"
    assert "ApproveRefund" in {item["actionType"] for item in actions["actions"]}
    assert audit["events"][0]["eventType"] == "object.created"


def test_action_contract_tool_returns_schema(context: Context) -> None:
    with _session() as session:
        payload = McpRuntime(session).call_tool(
            context.project_id,
            "describe_action",
            {"actionType": "ApproveRefund"},
            context.principal,
        )

    action = payload["action"]
    assert action["actionType"] == "ApproveRefund"
    assert action["targetObjectType"] == "Refund"
    assert action["requiresApproval"] is True
    assert "reason" in action["parameterSchema"]["properties"]
    assert action["mcp"]["toolName"] == "approve_refund"


def test_other_tenant_cannot_discover_project(context: Context) -> None:
    other = Principal(
        subject="other-tenant",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
        is_development=True,
    )
    with _session() as session, pytest.raises(ProjectNotFound):
        McpRuntime(session).list_tools(context.project_id, other)


def test_scoped_provider_maps_scope_failure(context: Context) -> None:
    other = Principal(
        subject="other-tenant",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
        is_development=True,
    )
    with _session() as session, pytest.raises(McpToolFailure) as exc:
        ScopedMcpRuntime(McpRuntime(session), context.project_id, other).list_tools()

    assert exc.value.code == "PROJECT_NOT_FOUND"


def test_missing_object_is_a_structured_tool_failure(context: Context) -> None:
    with _session() as session, pytest.raises(McpToolFailure) as exc:
        McpRuntime(session).call_tool(
            context.project_id,
            "get_object",
            {"objectType": "Order", "primaryKey": "NOPE"},
            context.principal,
        )

    assert exc.value.code == "OBJECT_NOT_FOUND"
