"""Minimal stateless MCP JSON-RPC protocol for the ODP tool runtime.

The endpoint accepts JSON-RPC 2.0 messages and supports the subset of the MCP
server protocol needed by agents: ``initialize``, ``ping``, ``tools/list``, and
``tools/call``. Responses use plain JSON, which is valid for the Streamable HTTP
transport. Sessions are intentionally stateless so any API replica can answer.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Protocol

from odp_core.ids import uuid7
from odp_db.mcp_runtime import McpTool, McpToolFailure

logger = logging.getLogger(__name__)

LATEST_PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


class ToolProvider(Protocol):
    def list_tools(self) -> list[McpTool]: ...

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class ProtocolOptions:
    server_name: str = "odp-mcp"
    server_version: str = "0.1.0"
    instructions: str = (
        "ODP exposes a published ontology as MCP tools. Start with "
        "list_object_types and describe_object_type, then use query_objects or "
        "get_object. Published action projections become write tools; every action "
        "call requires idempotencyKey and may return proposal=true until an approver "
        "completes it. Actor and project scope come from the MCP connection; tools "
        "never accept raw SQL or arbitrary HTTP."
    )


def handle_message(
    message: Any,
    *,
    scoped: ToolProvider | None,
    options: ProtocolOptions,
    request_id: str,
) -> dict[str, Any] | None:
    """Handle one JSON-RPC message; return ``None`` for notifications."""

    if not isinstance(message, dict):
        return _error_response(None, INVALID_REQUEST, "message must be an object", request_id)

    if message.get("jsonrpc") != "2.0":
        return _error_response(
            message.get("id"),
            INVALID_REQUEST,
            "jsonrpc must be '2.0'",
            request_id,
        )

    method = message.get("method")
    if not isinstance(method, str):
        return _error_response(
            message.get("id"),
            INVALID_REQUEST,
            "method must be a string",
            request_id,
        )

    is_notification = "id" not in message
    if is_notification:
        return None

    message_id = message.get("id")
    params = message.get("params")
    params = params if isinstance(params, dict) else None

    if method == "initialize":
        return _result(message_id, _initialize_result(params, options))
    if method == "ping":
        return _result(message_id, {})
    if method == "tools/list":
        if scoped is None:
            return _project_required(message_id, request_id)
        return _list_tools(message_id, scoped, request_id)
    if method == "tools/call":
        if scoped is None:
            return _project_required(message_id, request_id)
        return _call_tool(message_id, params, scoped, request_id)

    return _error_response(
        message_id,
        METHOD_NOT_FOUND,
        f"method not found: {method}",
        request_id,
        data={"method": method},
    )


def handle_payload(
    payload: Any,
    *,
    scoped: ToolProvider | None,
    options: ProtocolOptions,
    request_id: str,
) -> Any:
    """Handle a single message or a JSON-RPC batch."""

    if isinstance(payload, list):
        if not payload:
            return _error_response(None, INVALID_REQUEST, "empty batch", request_id)
        responses = [
            response
            for response in (
                handle_message(
                    message,
                    scoped=scoped,
                    options=options,
                    request_id=request_id,
                )
                for message in payload
            )
            if response is not None
        ]
        return responses or None
    return handle_message(
        payload,
        scoped=scoped,
        options=options,
        request_id=request_id,
    )


def parse_error(request_id: str) -> dict[str, Any]:
    """Build a JSON-RPC parse-error response for malformed request bodies."""

    return _error_response(None, PARSE_ERROR, "parse error", request_id)


def _initialize_result(
    params: dict[str, Any] | None,
    options: ProtocolOptions,
) -> dict[str, Any]:
    requested = params.get("protocolVersion") if params else None
    protocol_version = (
        requested if requested in SUPPORTED_PROTOCOL_VERSIONS else LATEST_PROTOCOL_VERSION
    )
    return {
        "protocolVersion": protocol_version,
        "capabilities": {
            "tools": {"listChanged": False},
        },
        "serverInfo": {
            "name": options.server_name,
            "version": options.server_version,
        },
        "instructions": options.instructions,
    }


def _list_tools(
    message_id: Any,
    scoped: ToolProvider,
    request_id: str,
) -> dict[str, Any]:
    try:
        tools = scoped.list_tools()
    except McpToolFailure as exc:
        return _error_response(
            message_id,
            INVALID_PARAMS,
            exc.message,
            request_id,
            data=exc.to_dict(),
        )
    except Exception:  # pragma: no cover - defensive protocol boundary
        logger.exception("mcp.tools_list_failed", extra={"requestId": request_id})
        return _error_response(
            message_id,
            INTERNAL_ERROR,
            "tool discovery failed",
            request_id,
            data={"code": "INTERNAL_ERROR"},
        )
    return _result(message_id, {"tools": [tool.to_dict() for tool in tools]})


def _call_tool(
    message_id: Any,
    params: dict[str, Any] | None,
    scoped: ToolProvider,
    request_id: str,
) -> dict[str, Any]:
    if params is None:
        return _error_response(
            message_id,
            INVALID_PARAMS,
            "tools/call requires params",
            request_id,
            data={"code": "INVALID_ARGUMENTS"},
        )
    name = params.get("name")
    arguments = params.get("arguments", {})
    if not isinstance(name, str) or not name.strip():
        return _error_response(
            message_id,
            INVALID_PARAMS,
            "tools/call requires a non-empty tool name",
            request_id,
            data={"code": "INVALID_ARGUMENTS", "field": "name"},
        )
    if not isinstance(arguments, dict):
        return _error_response(
            message_id,
            INVALID_PARAMS,
            "tools/call arguments must be an object",
            request_id,
            data={"code": "INVALID_ARGUMENTS", "field": "arguments"},
        )

    try:
        names = {tool.name for tool in scoped.list_tools()}
    except McpToolFailure as exc:
        return _error_response(
            message_id,
            INVALID_PARAMS,
            exc.message,
            request_id,
            data=exc.to_dict(),
        )
    except Exception:  # pragma: no cover - defensive protocol boundary
        logger.exception("mcp.tools_list_failed", extra={"requestId": request_id})
        return _error_response(
            message_id,
            INTERNAL_ERROR,
            "tool discovery failed",
            request_id,
            data={"code": "INTERNAL_ERROR"},
        )
    if name not in names:
        return _error_response(
            message_id,
            INVALID_PARAMS,
            f"unknown tool: {name}",
            request_id,
            data={"code": "TOOL_NOT_FOUND", "name": name},
        )

    try:
        payload = scoped.call_tool(name, arguments)
    except McpToolFailure as exc:
        error = exc.to_dict()
        error["requestId"] = request_id
        return _result(
            message_id,
            {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps({"error": error}, ensure_ascii=False),
                    }
                ],
                "structuredContent": {"error": error},
                "isError": True,
            },
        )
    except Exception:  # pragma: no cover - defensive protocol boundary
        logger.exception("mcp.tool_failed", extra={"tool": name, "requestId": request_id})
        return _error_response(
            message_id,
            INTERNAL_ERROR,
            "tool execution failed",
            request_id,
            data={"code": "INTERNAL_ERROR"},
        )

    return _result(
        message_id,
        {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(payload, ensure_ascii=False, default=str),
                }
            ],
            "structuredContent": payload,
            "isError": False,
        },
    )


def _project_required(message_id: Any, request_id: str) -> dict[str, Any]:
    return _error_response(
        message_id,
        INVALID_PARAMS,
        "X-Project-Id is required for project tool calls",
        request_id,
        data={"code": "PROJECT_REQUIRED", "header": "X-Project-Id"},
    )


def _result(message_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _error_response(
    message_id: Any,
    code: int,
    message: str,
    request_id: str,
    *,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = dict(data or {})
    payload.setdefault("requestId", request_id)
    return {
        "jsonrpc": "2.0",
        "id": message_id,
        "error": {
            "code": code,
            "message": message,
            "data": payload,
        },
    }


def new_request_id() -> str:
    return str(uuid7())
