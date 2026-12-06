"""MCP protocol and discovery tests."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_mcp_runtime as get_api_mcp_runtime
from odp_api.dependencies import get_principal as get_api_principal
from odp_api.main import app as api_app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.mcp_runtime import BUILDER_TOOL_NAMES, McpTool, McpToolFailure
from odp_mcp.main import app as mcp_app
from odp_mcp.main import get_mcp_runtime, get_principal
from odp_mcp.protocol import ProtocolOptions, handle_message

PROJECT_ID = uuid.uuid4()


def _principal() -> Principal:
    return Principal(
        subject="mcp-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        is_development=True,
    )


class FakeRuntime:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def list_tools(self, project_id: uuid.UUID, principal: Principal) -> list[McpTool]:
        assert project_id == PROJECT_ID
        assert principal.subject == "mcp-test"
        return [
            McpTool(
                name="query_objects",
                title="Query objects",
                description="Query objects.",
                input_schema={
                    "type": "object",
                    "properties": {"objectType": {"type": "string"}},
                    "required": ["objectType"],
                    "additionalProperties": False,
                },
            )
        ]

    def call_tool(
        self,
        project_id: uuid.UUID,
        name: str,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        assert project_id == PROJECT_ID
        assert principal.subject == "mcp-test"
        self.calls.append((name, arguments))
        if arguments.get("objectType") == "Missing":
            raise McpToolFailure(
                "OBJECT_NOT_FOUND",
                "object not found",
                details=[{"objectType": "Missing"}],
            )
        return {
            "objectType": arguments["objectType"],
            "total": 0,
            "items": [],
            "limit": 50,
            "offset": 0,
        }


@pytest.fixture()
def client() -> Iterator[TestClient]:
    fake = FakeRuntime()
    mcp_app.dependency_overrides[get_principal] = _principal
    mcp_app.dependency_overrides[get_mcp_runtime] = lambda: fake
    with TestClient(mcp_app) as test_client:
        test_client.fake_runtime = fake  # type: ignore[attr-defined]
        yield test_client
    mcp_app.dependency_overrides.clear()


def _post(client: TestClient, payload: Any, *, project: bool = True) -> Any:
    headers = {"X-Project-Id": str(PROJECT_ID)} if project else {}
    response = client.post("/mcp", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_mcp_health() -> None:
    with TestClient(mcp_app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_initialize_negotiates_protocol_and_advertises_tools(client: TestClient) -> None:
    payload = _post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26"},
        },
        project=False,
    )

    result = payload["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["capabilities"]["tools"]["listChanged"] is False
    assert result["serverInfo"]["name"] == "odp-mcp"
    assert "list_object_types" in result["instructions"]


def test_initialize_falls_back_to_latest_version(client: TestClient) -> None:
    payload = _post(
        client,
        {
            "jsonrpc": "2.0",
            "id": "init",
            "method": "initialize",
            "params": {"protocolVersion": "1999-01-01"},
        },
        project=False,
    )

    assert payload["result"]["protocolVersion"] == "2025-06-18"


def test_ping(client: TestClient) -> None:
    payload = _post(client, {"jsonrpc": "2.0", "id": 2, "method": "ping"}, project=False)

    assert payload == {"jsonrpc": "2.0", "id": 2, "result": {}}


def test_initialized_notification_returns_accepted(client: TestClient) -> None:
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"X-Project-Id": str(PROJECT_ID)},
    )

    assert response.status_code == 202
    assert response.content == b""


def test_tools_list_requires_project_header(client: TestClient) -> None:
    payload = _post(client, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}, project=False)

    assert payload["error"]["code"] == -32602
    assert payload["error"]["data"]["code"] == "PROJECT_REQUIRED"


def test_tools_list_returns_registry(client: TestClient) -> None:
    payload = _post(client, {"jsonrpc": "2.0", "id": 4, "method": "tools/list"})

    tools = payload["result"]["tools"]
    assert [tool["name"] for tool in tools] == ["query_objects"]
    assert tools[0]["annotations"]["readOnlyHint"] is True
    assert tools[0]["inputSchema"]["required"] == ["objectType"]


def test_tools_call_returns_structured_content(client: TestClient) -> None:
    payload = _post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "query_objects",
                "arguments": {"objectType": "WorkOrder"},
            },
        },
    )

    result = payload["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["objectType"] == "WorkOrder"
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    assert client.fake_runtime.calls == [("query_objects", {"objectType": "WorkOrder"})]  # type: ignore[attr-defined]


def test_tools_call_reports_tool_failure_as_result(client: TestClient) -> None:
    payload = _post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "query_objects", "arguments": {"objectType": "Missing"}},
        },
    )

    result = payload["result"]
    error = result["structuredContent"]["error"]
    assert result["isError"] is True
    assert error["code"] == "OBJECT_NOT_FOUND"
    assert error["details"] == [{"objectType": "Missing"}]
    assert error["requestId"]


def test_tools_call_unknown_tool_is_jsonrpc_error(client: TestClient) -> None:
    payload = _post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "run_sql", "arguments": {}},
        },
    )

    assert payload["error"]["code"] == -32602
    assert payload["error"]["data"]["code"] == "TOOL_NOT_FOUND"


def test_tools_call_requires_arguments_object(client: TestClient) -> None:
    payload = _post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "query_objects", "arguments": ["bad"]},
        },
    )

    assert payload["error"]["code"] == -32602
    assert payload["error"]["data"]["code"] == "INVALID_ARGUMENTS"


def test_batch_requests_are_supported(client: TestClient) -> None:
    payload = _post(
        client,
        [
            {"jsonrpc": "2.0", "id": 9, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        ],
        project=False,
    )

    assert payload == [{"jsonrpc": "2.0", "id": 9, "result": {}}]


def test_invalid_json_returns_parse_error(client: TestClient) -> None:
    response = client.post(
        "/mcp",
        content=b"{not json",
        headers={"Content-Type": "application/json", "X-Project-Id": str(PROJECT_ID)},
    )

    assert response.status_code == 200
    assert response.json()["error"]["code"] == -32700


def test_unknown_method_is_jsonrpc_error(client: TestClient) -> None:
    payload = _post(
        client,
        {"jsonrpc": "2.0", "id": 10, "method": "resources/list"},
    )

    assert payload["error"]["code"] == -32601


def test_invalid_project_header_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 11, "method": "tools/list"},
        headers={"X-Project-Id": "not-a-uuid"},
    )

    assert response.status_code == 200
    assert response.json()["error"]["data"]["code"] == "INVALID_PROJECT"


def test_get_mcp_is_method_not_allowed() -> None:
    with TestClient(mcp_app) as client:
        response = client.get("/mcp")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_llms_txt_lists_transport_and_tools() -> None:
    with TestClient(mcp_app) as client:
        response = client.get("/llms.txt")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "X-Project-Id" in response.text
    assert "query_objects" in response.text
    assert "semantic_search" in response.text
    assert "get_ontology_draft" in response.text
    assert "submit_publish_proposal" in response.text
    assert "no `publish` tool" in response.text
    assert "/mcp" in response.text


def test_builder_profile_has_no_publish_tool() -> None:
    assert len(BUILDER_TOOL_NAMES) == 6
    assert "submit_publish_proposal" in BUILDER_TOOL_NAMES
    assert not any(name == "publish" or name.startswith("publish_") for name in BUILDER_TOOL_NAMES)


def test_protocol_rejects_missing_project_for_tools() -> None:
    response = handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        scoped=None,
        options=ProtocolOptions(),
        request_id="req-1",
    )

    assert response is not None
    assert response["error"]["data"]["code"] == "PROJECT_REQUIRED"


def test_tools_list_maps_scope_failure() -> None:
    class FailingProvider:
        def list_tools(self) -> list[McpTool]:
            raise McpToolFailure("PROJECT_NOT_FOUND", "project not found")

        def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            raise AssertionError("not called")

    response = handle_message(
        {"jsonrpc": "2.0", "id": 12, "method": "tools/list"},
        scoped=FailingProvider(),
        options=ProtocolOptions(),
        request_id="req-2",
    )

    assert response is not None
    assert response["error"]["code"] == -32602
    assert response["error"]["data"]["code"] == "PROJECT_NOT_FOUND"


# ----------------------------------------------------------------------
# API discovery endpoint
# ----------------------------------------------------------------------


class FakeApiRuntime:
    def list_tools(self, project_id: uuid.UUID, principal: Principal) -> list[McpTool]:
        assert project_id == PROJECT_ID
        return [
            McpTool(
                name="get_object",
                title="Get object",
                description="Get one object.",
                input_schema={"type": "object", "properties": {}},
            )
        ]


@pytest.fixture()
def api_client() -> Iterator[TestClient]:
    api_app.dependency_overrides[get_api_principal] = _principal
    api_app.dependency_overrides[get_api_mcp_runtime] = lambda: FakeApiRuntime()
    with TestClient(api_app) as client:
        yield client
    api_app.dependency_overrides.clear()


def test_api_discovery_lists_tools(api_client: TestClient) -> None:
    response = api_client.get(f"/api/v1/projects/{PROJECT_ID}/mcp/tools")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert [tool["name"] for tool in payload["tools"]] == ["get_object"]
    tool = payload["tools"][0]
    assert tool["title"] == "Get object"
    assert tool["inputSchema"] == {"type": "object", "properties": {}}
    assert tool["annotations"]["readOnlyHint"] is True


def test_api_discovery_is_in_openapi() -> None:
    schema = api_app.openapi()
    path = "/api/v1/projects/{project_id}/mcp/tools"

    assert path in schema["paths"]
    assert "get" in schema["paths"][path]
