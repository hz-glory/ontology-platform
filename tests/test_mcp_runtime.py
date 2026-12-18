"""MCP registry and read-tool dispatch tests with fake services."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.mcp_runtime import McpRuntime, McpToolFailure
from odp_db.models import ActionTypeIndex, LinkTypeIndex, ObjectTypeIndex
from odp_db.object_service import (
    ObjectLinkPage,
    ObjectLinkView,
    ObjectNotFound,
    ObjectPage,
    ObjectSummary,
    ObjectView,
)

PROJECT_ID = uuid.uuid4()
PRINCIPAL = Principal(
    subject="registry-test",
    actor_type=ActorType.DEVELOPMENT,
    roles=frozenset({Role.OWNER}),
    is_development=True,
)


def _object_type() -> ObjectTypeIndex:
    return ObjectTypeIndex(
        version_id=uuid.uuid4(),
        api_name="WorkOrder",
        primary_key="workOrderId",
        title_key="workOrderNumber",
        config_json={
            "apiName": "WorkOrder",
            "displayName": "Work order",
            "description": "A production work order.",
            "primaryKey": "workOrderId",
            "titleKey": "workOrderNumber",
            "properties": [
                {
                    "apiName": "workOrderId",
                    "displayName": "Work order ID",
                    "dataType": {"type": "string"},
                    "required": True,
                },
                {
                    "apiName": "status",
                    "displayName": "Status",
                    "dataType": {"type": "enum", "values": ["released", "done"]},
                },
            ],
            "projections": {"mcp": {"enabled": True, "toolName": "work_order"}},
        },
    )


def _link_type() -> LinkTypeIndex:
    return LinkTypeIndex(
        version_id=uuid.uuid4(),
        api_name="WorkOrderProducesBatch",
        from_type="WorkOrder",
        to_type="Batch",
        cardinality="one_to_many",
        config_json={
            "apiName": "WorkOrderProducesBatch",
            "displayName": "Produces batch",
            "projections": {"mcp": {"enabled": True, "toolName": "work_order_batches"}},
        },
    )


def _incoming_link_type() -> LinkTypeIndex:
    return LinkTypeIndex(
        version_id=uuid.uuid4(),
        api_name="MachineRunsWorkOrder",
        from_type="Machine",
        to_type="WorkOrder",
        cardinality="one_to_many",
        config_json={"apiName": "MachineRunsWorkOrder", "displayName": "Runs work order"},
    )


def _action_type() -> ActionTypeIndex:
    return ActionTypeIndex(
        version_id=uuid.uuid4(),
        api_name="ReleaseWorkOrder",
        target_object_type="WorkOrder",
        config_json={
            "apiName": "ReleaseWorkOrder",
            "displayName": "Release work order",
            "description": "Release a work order to the shop floor.",
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": True},
            },
            "projections": {
                "mcp": {
                    "enabled": True,
                    "toolName": "release_work_order",
                    "scopes": ["work-order:write"],
                }
            },
        },
    )


class FakeOntology:
    def list_object_types(self, project_id: uuid.UUID, principal: Principal) -> list[Any]:
        return [_object_type()]

    def get_object_type(self, project_id: uuid.UUID, api_name: str, principal: Principal) -> Any:
        assert api_name == "WorkOrder"
        return _object_type()

    def list_link_types(self, project_id: uuid.UUID, principal: Principal) -> list[Any]:
        return [_link_type(), _incoming_link_type()]

    def list_action_types(self, project_id: uuid.UUID, principal: Principal) -> list[Any]:
        return [_action_type()]


class FakeObjects:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def list_objects(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
        **kwargs: Any,
    ) -> ObjectPage:
        self.calls.append({"object_type": object_type, **kwargs})
        return ObjectPage(
            items=(_view(),),
            total=1,
            limit=kwargs.get("limit", 50),
            offset=kwargs.get("offset", 0),
        )

    def get_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
    ) -> ObjectView:
        if primary_key == "missing":
            raise ObjectNotFound(object_type, primary_key)
        return _view()

    def list_links(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        link_type: str,
        principal: Principal,
        **kwargs: Any,
    ) -> ObjectLinkPage:
        assert link_type in {"WorkOrderProducesBatch", "MachineRunsWorkOrder"}
        return ObjectLinkPage(
            links=(
                ObjectLinkView(
                    link_id=uuid.uuid4(),
                    link_type=link_type,
                    direction=kwargs.get("direction") or "outgoing",
                    object=ObjectSummary(
                        id=uuid.uuid4(),
                        object_type="Batch",
                        primary_key="B-1",
                        title="Batch 1",
                        revision=1,
                    ),
                ),
            ),
            total=1,
            limit=kwargs.get("limit", 50),
            offset=kwargs.get("offset", 0),
        )


class FakeActions:
    def __init__(self) -> None:
        self.executions: list[dict[str, Any]] = []

    def get_contract(self, project_id: uuid.UUID, action_type: str, principal: Principal) -> Any:
        assert action_type == "ReleaseWorkOrder"
        return FakeContract()

    def get_execution(
        self, project_id: uuid.UUID, execution_id: uuid.UUID, principal: Principal
    ) -> Any:
        return FakeExecution(execution_id)

    def execute(
        self,
        project_id: uuid.UUID,
        action_type: str,
        parameters: dict[str, Any],
        principal: Principal,
        *,
        idempotency_key: str,
    ) -> Any:
        self.executions.append(
            {
                "project_id": project_id,
                "action_type": action_type,
                "parameters": parameters,
                "principal": principal,
                "idempotency_key": idempotency_key,
            }
        )
        return FakeExecution(uuid.uuid4(), status="pending_approval")


class FakeContract:
    action_type = "ReleaseWorkOrder"
    display_name = "Release work order"
    description = "Release a work order to the shop floor."
    requires_approval = True
    risk_tier = "medium"
    parameter_schema = {
        "type": "object",
        "properties": {
            "workOrder": {
                "type": "object",
                "properties": {"primaryKey": {"type": "string"}},
                "required": ["primaryKey"],
                "additionalProperties": False,
            },
            "reason": {"type": "string"},
        },
        "required": ["workOrder"],
        "additionalProperties": False,
    }
    action_config = {
        "projections": {
            "mcp": {
                "enabled": True,
                "toolName": "release_work_order",
                "scopes": ["work-order:write"],
            }
        }
    }

    def to_dict(self) -> dict[str, Any]:
        return {
            "actionType": "ReleaseWorkOrder",
            "displayName": "Release work order",
            "version": 4,
        }


class FakeExecution:
    def __init__(self, execution_id: uuid.UUID, *, status: str = "succeeded") -> None:
        self.id = execution_id
        self.status = status

    def to_dict(self) -> dict[str, Any]:
        return {"id": str(self.id), "status": self.status}


class FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []
        self.commits = 0

    def get(self, model: Any, identifier: uuid.UUID) -> Any:
        if model.__name__ == "Project":
            return SimpleNamespace(id=identifier, tenant_id=uuid.uuid4())
        return None

    def add(self, item: Any) -> None:
        self.added.append(item)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        pass


def _view() -> ObjectView:
    now = datetime(2026, 11, 5, tzinfo=UTC)
    return ObjectView(
        id=uuid.uuid4(),
        object_type="WorkOrder",
        primary_key="WO-1",
        title="WO-1",
        data={"workOrderId": "WO-1", "status": "released"},
        revision=1,
        deleted_at=None,
        created_at=now,
        updated_at=now,
    )


@pytest.fixture()
def runtime() -> McpRuntime:
    instance = McpRuntime(session=FakeSession())
    instance._ontology = FakeOntology()  # type: ignore[assignment]
    instance._objects = FakeObjects()  # type: ignore[assignment]
    instance._actions = FakeActions()  # type: ignore[assignment]
    return instance


def test_catalog_is_derived_from_published_schema(runtime: McpRuntime) -> None:
    tools = runtime.list_tools(PROJECT_ID, PRINCIPAL)

    assert [tool.name for tool in tools] == [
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
        "release_work_order",
        "get_ontology_draft",
        "update_ontology_draft",
        "validate_ontology_draft",
        "diff_ontology_draft",
        "submit_publish_proposal",
        "list_publish_proposals",
    ]
    query = next(tool for tool in tools if tool.name == "query_objects")
    assert "WorkOrder" in query.description
    assert query.input_schema["required"] == ["objectType"]
    assert query.to_dict()["annotations"]["readOnlyHint"] is True


def test_catalog_adds_action_tools_with_idempotency_key(runtime: McpRuntime) -> None:
    tool = next(
        tool
        for tool in runtime.list_tools(PROJECT_ID, PRINCIPAL)
        if tool.name == "release_work_order"
    )

    assert tool.action_type == "ReleaseWorkOrder"
    assert tool.read_only is False
    assert tool.destructive is False
    assert "human approval" in tool.description
    assert tool.input_schema["required"] == ["workOrder", "idempotencyKey"]
    assert tool.input_schema["additionalProperties"] is False
    annotations = tool.to_dict()["annotations"]
    assert annotations["readOnlyHint"] is False
    assert annotations["destructiveHint"] is False
    assert annotations["idempotentHint"] is True


def test_action_tool_requires_idempotency_key(runtime: McpRuntime) -> None:
    with pytest.raises(McpToolFailure) as exc:
        runtime.call_tool(
            PROJECT_ID,
            "release_work_order",
            {"workOrder": {"primaryKey": "WO-1"}},
            PRINCIPAL,
        )

    assert exc.value.code == "IDEMPOTENCY_KEY_REQUIRED"
    assert exc.value.details == [{"field": "idempotencyKey"}]


def test_action_tool_dispatches_and_writes_audit(runtime: McpRuntime) -> None:
    payload = runtime.call_tool(
        PROJECT_ID,
        "release_work_order",
        {"workOrder": {"primaryKey": "WO-1"}, "reason": "demo", "idempotencyKey": "mcp-1"},
        PRINCIPAL,
    )

    call = runtime._actions.executions[0]  # type: ignore[attr-defined]
    assert call["action_type"] == "ReleaseWorkOrder"
    assert call["parameters"] == {"workOrder": {"primaryKey": "WO-1"}, "reason": "demo"}
    assert call["idempotency_key"] == "mcp-1"
    assert payload["proposal"] is True
    assert payload["execution"]["status"] == "pending_approval"

    session = runtime._session  # type: ignore[attr-defined]
    assert session.commits == 1
    audit = session.added[0]
    assert audit.event_type == "mcp.tool_called"
    assert audit.resource_type == "action_execution"
    assert audit.event_metadata["tool"] == "release_work_order"
    assert audit.event_metadata["actionType"] == "ReleaseWorkOrder"
    assert audit.event_metadata["proposal"] is True


def test_list_object_types_returns_projection_names(runtime: McpRuntime) -> None:
    payload = runtime.call_tool(PROJECT_ID, "list_object_types", {}, PRINCIPAL)

    item = payload["objectTypes"][0]
    assert item["apiName"] == "WorkOrder"
    assert item["propertyCount"] == 2
    assert item["mcpToolName"] == "work_order"


def test_describe_object_type_includes_links_and_actions(runtime: McpRuntime) -> None:
    payload = runtime.call_tool(
        PROJECT_ID,
        "describe_object_type",
        {"objectType": "WorkOrder"},
        PRINCIPAL,
    )

    assert payload["primaryKey"] == "workOrderId"
    assert payload["properties"][0]["apiName"] == "workOrderId"
    assert {link["apiName"] for link in payload["links"]} == {
        "WorkOrderProducesBatch",
        "MachineRunsWorkOrder",
    }
    directions = {link["apiName"]: link["direction"] for link in payload["links"]}
    assert directions["WorkOrderProducesBatch"] == "outgoing"
    assert directions["MachineRunsWorkOrder"] == "incoming"
    assert payload["actions"][0]["actionType"] == "ReleaseWorkOrder"
    assert payload["actions"][0]["requiresApproval"] is True


def test_query_objects_maps_filters_sorts_and_paging(runtime: McpRuntime) -> None:
    payload = runtime.call_tool(
        PROJECT_ID,
        "query_objects",
        {
            "objectType": "WorkOrder",
            "query": "WO",
            "filters": [{"property": "status", "operator": "eq", "value": "released"}],
            "sorts": [{"property": "status", "direction": "desc"}],
            "limit": 10,
            "offset": 5,
        },
        PRINCIPAL,
    )

    call = runtime._objects.calls[0]  # type: ignore[attr-defined]
    assert call["object_type"] == "WorkOrder"
    assert call["query"] == "WO"
    assert call["limit"] == 10
    assert call["offset"] == 5
    assert call["filters"][0].property == "status"
    assert call["filters"][0].operator == "eq"
    assert call["sorts"][0].direction == "desc"
    assert payload["total"] == 1
    assert payload["items"][0]["primaryKey"] == "WO-1"


def test_query_objects_rejects_unknown_arguments(runtime: McpRuntime) -> None:
    with pytest.raises(McpToolFailure) as exc:
        runtime.call_tool(
            PROJECT_ID,
            "query_objects",
            {"objectType": "WorkOrder", "sql": "select 1"},
            PRINCIPAL,
        )

    assert exc.value.code == "INVALID_ARGUMENTS"
    assert exc.value.details == [{"fields": ["sql"]}]


def test_missing_required_argument_is_structured(runtime: McpRuntime) -> None:
    with pytest.raises(McpToolFailure) as exc:
        runtime.call_tool(PROJECT_ID, "get_object", {"objectType": "WorkOrder"}, PRINCIPAL)

    assert exc.value.code == "INVALID_ARGUMENTS"
    assert exc.value.details == [{"field": "primaryKey"}]


def test_domain_error_is_mapped(runtime: McpRuntime) -> None:
    with pytest.raises(McpToolFailure) as exc:
        runtime.call_tool(
            PROJECT_ID,
            "get_object",
            {"objectType": "WorkOrder", "primaryKey": "missing"},
            PRINCIPAL,
        )

    assert exc.value.code == "OBJECT_NOT_FOUND"
    assert exc.value.details == [{"objectType": "WorkOrder", "primaryKey": "missing"}]


def test_unknown_tool_is_structured(runtime: McpRuntime) -> None:
    with pytest.raises(McpToolFailure) as exc:
        runtime.call_tool(PROJECT_ID, "run_sql", {}, PRINCIPAL)

    assert exc.value.code == "TOOL_NOT_FOUND"


def test_list_actions_includes_mcp_projection(runtime: McpRuntime) -> None:
    payload = runtime.call_tool(PROJECT_ID, "list_actions", {}, PRINCIPAL)

    action = payload["actions"][0]
    assert action["actionType"] == "ReleaseWorkOrder"
    assert action["targetObjectType"] == "WorkOrder"
    assert action["requiresApproval"] is True
    assert action["mcp"] == {
        "enabled": True,
        "toolName": "release_work_order",
        "description": None,
        "scopes": ["work-order:write"],
    }


def test_describe_action_uses_contract_and_projection(runtime: McpRuntime) -> None:
    payload = runtime.call_tool(
        PROJECT_ID,
        "describe_action",
        {"actionType": "ReleaseWorkOrder"},
        PRINCIPAL,
    )

    assert payload["action"]["actionType"] == "ReleaseWorkOrder"
    assert payload["action"]["mcp"]["toolName"] == "release_work_order"


def test_get_action_execution_parses_uuid(runtime: McpRuntime) -> None:
    execution_id = uuid.uuid4()
    payload = runtime.call_tool(
        PROJECT_ID,
        "get_action_execution",
        {"executionId": str(execution_id)},
        PRINCIPAL,
    )

    assert payload["execution"]["id"] == str(execution_id)


def test_get_action_execution_rejects_bad_uuid(runtime: McpRuntime) -> None:
    with pytest.raises(McpToolFailure) as exc:
        runtime.call_tool(
            PROJECT_ID,
            "get_action_execution",
            {"executionId": "not-a-uuid"},
            PRINCIPAL,
        )

    assert exc.value.code == "INVALID_ARGUMENTS"


def test_list_links_without_link_type_merges_all_relations(runtime: McpRuntime) -> None:
    payload = runtime.call_tool(
        PROJECT_ID,
        "list_links",
        {"objectType": "WorkOrder", "primaryKey": "WO-1"},
        PRINCIPAL,
    )

    assert payload["total"] == 2
    assert {link["linkType"] for link in payload["links"]} == {
        "WorkOrderProducesBatch",
        "MachineRunsWorkOrder",
    }
