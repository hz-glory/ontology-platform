"""MCP tool discovery endpoint.

The MCP service is the runtime entry point. This API endpoint mirrors the same
registry so builders, docs, and agents can discover tools without opening an MCP
connection.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import McpRuntimeDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import McpToolListResponse, McpToolResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["mcp"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/mcp/tools",
    response_model=McpToolListResponse,
)
def list_mcp_tools_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    runtime: McpRuntimeDep,
) -> McpToolListResponse:
    tools = runtime.list_tools(project_id, principal)
    return McpToolListResponse(
        tools=[
            McpToolResponse(
                name=tool.name,
                title=tool.title,
                description=tool.description,
                input_schema=tool.input_schema,
                annotations=tool.to_dict()["annotations"],
            )
            for tool in tools
        ]
    )
