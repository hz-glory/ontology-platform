"""PostgreSQL integration tests for the MCP read-only runtime."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import AuthorizationError, Principal, ScopeRequiredError
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.action_service import ActionService
from odp_db.api_key_service import ApiKeyService
from odp_db.embedding_service import SemanticSearchService
from odp_db.mcp_runtime import BUILDER_TOOL_NAMES, McpRuntime, McpToolFailure, ScopedMcpRuntime
from odp_db.models import (
    ActionApproval,
    ActionExecution,
    AuditEvent,
    ObjectRecord,
    OutboxEvent,
    Project,
    Tenant,
)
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


def _refund_data() -> dict[str, Any]:
    return {
        "refundId": "RF-1",
        "refundNumber": "REF-1001",
        "amount": {"amount": "50.00", "currency": "CNY"},
        "status": "pending",
        "reason": "damaged item",
        "requestedAt": "2026-10-28T10:00:00Z",
        "orderId": "O-1",
    }


def _action_pack() -> dict[str, Any]:
    """Load the retail pack without the D9-only approver-group criterion.

    Group membership is not modelled on ``Principal`` yet, so the MCP approval
    test runs the real ``approve_refund`` tool with the finance-group gate
    removed. Role-based execute and approval permissions stay in place.
    """

    pack = load_document(PACK_PATH)
    spec = pack.get("spec") if isinstance(pack, dict) else None
    actions = spec.get("actionTypes") if isinstance(spec, dict) else None
    for action in actions if isinstance(actions, list) else []:
        if not isinstance(action, dict) or action.get("apiName") != "ApproveRefund":
            continue
        criteria = action.get("submissionCriteria")
        if isinstance(criteria, list):
            action["submissionCriteria"] = [
                item
                for item in criteria
                if not (
                    isinstance(item, dict)
                    and "user.groups.exists" in str(item.get("expression", ""))
                )
            ]
    return pack


@pytest.fixture()
def approval_context() -> Iterator[Context]:
    _require_tables()
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"mcp-{tenant_id.hex[:12]}",
                name="MCP Approval Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"mcp-{project_id.hex[:12]}",
                name="MCP Approval Project",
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
        install = service.import_pack(project_id, _action_pack(), None, principal)
        service.publish(project_id, install.revision, principal)
    with _session() as session:
        ObjectService(session).create_object(
            project_id,
            "Refund",
            _refund_data(),
            principal,
            idempotency_key="mcp-refund-1",
        )

    try:
        yield Context(tenant_id=tenant_id, project_id=project_id, principal=principal)
    finally:
        _cleanup(tenant_id)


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
        "semantic_search",
        "ontology_search",
        "ontology_submit_feedback",
        "ontology_create_page",
        "list_links",
        "list_actions",
        "describe_action",
        "get_action_execution",
        "list_audit_events",
        "create_object",
        "update_object",
        "approve_refund",
        "get_ontology_draft",
        "update_ontology_draft",
        "validate_ontology_draft",
        "diff_ontology_draft",
        "submit_publish_proposal",
        "list_publish_proposals",
    ]
    query = next(tool for tool in tools if tool.name == "query_objects")
    assert "Order" in query.description
    assert "Supplier" in query.description


def test_catalog_action_tool_requires_idempotency_key(context: Context) -> None:
    with _session() as session:
        tool = next(
            tool
            for tool in McpRuntime(session).list_tools(context.project_id, context.principal)
            if tool.name == "approve_refund"
        )

    assert tool.action_type == "ApproveRefund"
    assert tool.read_only is False
    assert tool.destructive is True
    assert tool.input_schema["required"] == ["refund", "approvedAmount", "reason", "idempotencyKey"]
    assert tool.input_schema["properties"]["idempotencyKey"]["maxLength"] == 255
    assert tool.to_dict()["annotations"]["readOnlyHint"] is False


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


def test_action_tool_creates_proposal_then_approver_executes(
    approval_context: Context,
) -> None:
    arguments = {
        "refund": {"primaryKey": "RF-1"},
        "approvedAmount": {"amount": "50.00", "currency": "CNY"},
        "reason": "approved by finance",
        "idempotencyKey": "mcp-approve-1",
    }
    with _session() as session:
        payload = McpRuntime(session).call_tool(
            approval_context.project_id,
            "approve_refund",
            arguments,
            approval_context.principal,
        )
    execution_id = uuid.UUID(payload["execution"]["id"])
    assert payload["tool"] == "approve_refund"
    assert payload["actionType"] == "ApproveRefund"
    assert payload["proposal"] is True
    assert payload["execution"]["status"] == "pending_approval"

    with _session() as session:
        replay = McpRuntime(session).call_tool(
            approval_context.project_id,
            "approve_refund",
            arguments,
            approval_context.principal,
        )
    assert replay["execution"]["id"] == str(execution_id)
    assert replay["proposal"] is True

    with _session() as session:
        approval = session.scalar(
            select(ActionApproval).where(ActionApproval.execution_id == execution_id)
        )
        assert approval is not None
        assert approval.status == "pending"
        assert approval.required_roles == ["finance-approver"]
        assert approval.requested_by_subject == approval_context.principal.subject

        execution = session.get(ActionExecution, execution_id)
        assert execution is not None
        assert execution.status == "pending_approval"

        audits: list[AuditEvent] = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "mcp.tool_called",
                    AuditEvent.resource_id == str(execution_id),
                )
            )
        )
        assert len(audits) == 2
        assert audits[0].event_metadata is not None
        assert audits[0].event_metadata["tool"] == "approve_refund"
        assert audits[0].event_metadata["actionType"] == "ApproveRefund"
        assert audits[0].event_metadata["proposal"] is True
        assert audits[0].event_metadata["idempotencyKey"] == "mcp-approve-1"

    approver = Principal(
        subject="mcp-finance-approver",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=approval_context.tenant_id,
        is_development=True,
    )
    with _session() as session:
        done = ActionService(session).approve_execution(
            approval_context.project_id,
            execution_id,
            approver,
            comment="approved by finance",
        )
    assert done.status == "succeeded"
    assert done.approval is not None
    assert done.approval.status == "approved"

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == approval_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "approved"
        assert refund.data["decisionNotes"] == "approved by finance"
        assert refund.data["approvedAmount"] == {"amount": 50.0, "currency": "CNY"}
        assert refund.revision == 2

        outbox: list[OutboxEvent] = list(
            session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.project_id == approval_context.project_id,
                    OutboxEvent.topic == "retail.refund.approved",
                )
            )
        )
        assert len(outbox) == 1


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


def test_catalog_includes_semantic_search_tool(context: Context) -> None:
    with _session() as session:
        tools = McpRuntime(session).list_tools(context.project_id, context.principal)

    tool = next(tool for tool in tools if tool.name == "semantic_search")
    assert tool.read_only is True
    assert tool.input_schema["required"] == ["objectType", "query"]


def test_semantic_search_tool_returns_hits_after_reindex(context: Context) -> None:
    with _session() as session:
        ObjectService(session).create_object(
            context.project_id,
            "Refund",
            _refund_data(),
            context.principal,
            idempotency_key="mcp-semantic-refund",
        )
        SemanticSearchService(session).reindex_object_type(
            context.project_id, "Refund", context.principal
        )

    with _session() as session:
        payload = McpRuntime(session).call_tool(
            context.project_id,
            "semantic_search",
            {"objectType": "Refund", "query": "damaged item", "limit": 5},
            context.principal,
        )

    assert payload["indexed"] >= 1
    assert payload["total"] == 1
    assert len(payload["items"]) == 1
    assert payload["items"][0]["score"] >= 0
    assert payload["items"][0]["object"]["primaryKey"] == "RF-1"


def test_semantic_search_tool_with_missing_arguments_is_structured_error(
    context: Context,
) -> None:
    with _session() as session, pytest.raises(McpToolFailure) as exc:
        McpRuntime(session).call_tool(
            context.project_id,
            "semantic_search",
            {"objectType": "Refund"},
            context.principal,
        )

    assert exc.value.code == "INVALID_ARGUMENTS"


# -- object write tools (PRD §5.12 P1: data:write + typed create/update) -------


def _viewer_principal(tenant_id: uuid.UUID) -> Principal:
    return Principal(
        subject="mcp-viewer",
        actor_type=ActorType.USER,
        roles=frozenset({Role.VIEWER}),
        tenant_id=tenant_id,
    )


def test_write_tools_hidden_and_blocked_for_viewer(context: Context) -> None:
    with _session() as session:
        runtime = McpRuntime(session)
        names = {tool.name for tool in runtime.list_tools(context.project_id, _viewer_principal(context.tenant_id))}
        assert "create_object" not in names
        assert "update_object" not in names
        assert "query_objects" in names

        with pytest.raises(McpToolFailure) as exc:
            runtime.call_tool(
                context.project_id,
                "create_object",
                {"objectType": "Order", "data": {}, "idempotencyKey": "viewer-key-1"},
                _viewer_principal(context.tenant_id),
            )

    # The handler is discoverable only for writer roles; a direct call is
    # still caught by the service-layer role gate.
    assert exc.value.code == "FORBIDDEN"


def test_create_object_tool_roundtrip_is_idempotent_and_audited(context: Context) -> None:
    arguments = {
        "objectType": "Order",
        "data": _order_data("O-TOOL-1", "ORD-2001"),
        "idempotencyKey": "mcp-data-entry-1",
    }
    with _session() as session:
        runtime = McpRuntime(session)
        created = runtime.call_tool(context.project_id, "create_object", dict(arguments), context.principal)
        repeated = runtime.call_tool(context.project_id, "create_object", dict(arguments), context.principal)

    assert created["object"]["primaryKey"] == "O-TOOL-1"
    assert created["object"]["title"] == "ORD-2001"
    # Same idempotency key + payload returns the original instance.
    assert repeated["object"]["id"] == created["object"]["id"]

    with _session() as session:
        audit = (
            session.query(AuditEvent)
            .filter(
                AuditEvent.project_id == context.project_id,
                AuditEvent.event_type == "mcp.tool_called",
                AuditEvent.resource_type == "object",
            )
            .all()
        )
    assert audit, "object write tools must write an mcp.tool_called audit row"
    metadata = audit[0].event_metadata or {}
    assert metadata["tool"] == "create_object"
    assert metadata["primaryKey"] == "O-TOOL-1"


def test_update_object_tool_uses_optimistic_revision(context: Context) -> None:
    with _session() as session:
        runtime = McpRuntime(session)
        created = runtime.call_tool(
            context.project_id,
            "create_object",
            {
                "objectType": "Order",
                "data": _order_data("O-TOOL-2", "ORD-2002"),
                "idempotencyKey": "mcp-data-entry-2",
            },
            context.principal,
        )
        revision = created["object"]["revision"]

        with pytest.raises(McpToolFailure) as conflict:
            runtime.call_tool(
                context.project_id,
                "update_object",
                {
                    "objectType": "Order",
                    "primaryKey": "O-TOOL-2",
                    "data": {"status": "submitted"},
                    "expectedRevision": revision + 5,
                    "idempotencyKey": "mcp-data-entry-3",
                },
                context.principal,
            )
        assert conflict.value.code == "VERSION_CONFLICT"

        updated = runtime.call_tool(
            context.project_id,
            "update_object",
            {
                "objectType": "Order",
                "primaryKey": "O-TOOL-2",
                "data": {"status": "submitted"},
                "expectedRevision": revision,
                "idempotencyKey": "mcp-data-entry-3",
            },
            context.principal,
        )

    assert updated["object"]["revision"] == revision + 1
    assert updated["object"]["data"]["status"] == "submitted"
    # Omitted properties keep their values.
    assert updated["object"]["data"]["orderNumber"] == "ORD-2002"


def test_api_key_data_write_scope_gates(context: Context) -> None:
    owner = context.principal
    with _session() as session:
        key_service = ApiKeyService(session)
        _key, data_raw = key_service.create_key(
            tenant_id=context.tenant_id,
            principal=owner,
            name="agent-data-entry",
            scopes=["data:write"],
        )
        _key, read_raw = key_service.create_key(
            tenant_id=context.tenant_id,
            principal=owner,
            name="agent-readonly",
            scopes=["read"],
        )
        session.commit()

    data_principal = key_service.resolve_api_key(data_raw)
    read_principal = key_service.resolve_api_key(read_raw)
    assert data_principal.api_key_scopes == frozenset({"data:write"})
    assert Role.OPERATOR in data_principal.roles
    assert Role.OPERATOR not in read_principal.roles

    with _session() as session:
        runtime = McpRuntime(session)
        tool_names = {tool.name for tool in runtime.list_tools(context.project_id, data_principal)}
        assert {"create_object", "update_object"} <= tool_names
        created = runtime.call_tool(
            context.project_id,
            "create_object",
            {
                "objectType": "Order",
                "data": _order_data("O-TOOL-3", "ORD-2003"),
                "idempotencyKey": "mcp-data-entry-4",
            },
            data_principal,
        )
        assert created["object"]["primaryKey"] == "O-TOOL-3"

    # A read-only key cannot write objects: the operator role gate fires
    # first (FORBIDDEN); scope errors surface when the role passes but the
    # key lacks the write capability (see the action case below).
    with _session() as session, pytest.raises(AuthorizationError) as role_exc:
        ObjectService(session).create_object(
            context.project_id,
            "Order",
            _order_data("O-TOOL-4", "ORD-2004"),
            read_principal,
            idempotency_key="mcp-data-entry-5",
        )
    assert role_exc.value.code == "FORBIDDEN"

    # A data-entry key cannot execute actions (write capability stays keyed).
    with _session() as session, pytest.raises(ScopeRequiredError) as action_exc:
        ActionService(session).execute(
            context.project_id,
            "ApproveRefund",
            _refund_data(),
            data_principal,
            idempotency_key="mcp-action-key-1",
        )
    assert action_exc.value.code == "SCOPE_REQUIRED"


def test_builder_profile_tools_govern_draft_and_proposal(context: Context) -> None:
    viewer = Principal(
        subject="mcp-integration-viewer",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
        tenant_id=context.tenant_id,
        is_development=True,
    )
    with _session() as session:
        runtime = McpRuntime(session)
        names = {tool.name for tool in runtime.list_tools(context.project_id, context.principal)}
        assert set(BUILDER_TOOL_NAMES) <= names
        assert "publish" not in names
        assert "get_ontology_draft" not in {
            tool.name for tool in runtime.list_tools(context.project_id, viewer)
        }

        draft = runtime.call_tool(
            context.project_id, "get_ontology_draft", {}, context.principal
        )
        revision = int(draft["draftRevision"])
        pack = copy.deepcopy(draft["schema"])
        pack["metadata"]["description"] = "updated through mcp builder profile"
        updated = runtime.call_tool(
            context.project_id,
            "update_ontology_draft",
            {"pack": pack, "expectedRevision": revision},
            context.principal,
        )
        assert updated["draftRevision"] > revision
        revision = int(updated["draftRevision"])

        validation = runtime.call_tool(
            context.project_id, "validate_ontology_draft", {}, context.principal
        )
        assert "ok" in validation
        diff = runtime.call_tool(
            context.project_id, "diff_ontology_draft", {}, context.principal
        )
        assert "summary" in diff

        proposal = runtime.call_tool(
            context.project_id,
            "submit_publish_proposal",
            {"expectedRevision": revision, "note": "proposed by MCP builder"},
            context.principal,
        )
        assert proposal["published"] is False
        assert proposal["status"] == "pending"
        listed = runtime.call_tool(
            context.project_id, "list_publish_proposals", {}, context.principal
        )
        assert any(item["id"] == proposal["id"] for item in listed["items"])

        with pytest.raises(McpToolFailure) as viewer_exc:
            runtime.call_tool(
                context.project_id, "get_ontology_draft", {}, viewer
            )
        assert viewer_exc.value.code == "BUILDER_PROFILE_REQUIRED"

        with pytest.raises(McpToolFailure) as publish_exc:
            runtime.call_tool(context.project_id, "publish", {}, context.principal)
        assert publish_exc.value.code == "TOOL_NOT_FOUND"
