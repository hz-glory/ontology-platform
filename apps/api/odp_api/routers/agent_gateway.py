"""Governed external agent MCP gateway endpoints (E6)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.agent_gateway_schemas import (
    GatewayClientListResponse,
    GatewayClientResponse,
    GatewayInvokeRequest,
    GatewayRegisterRequest,
    GatewayRegisterResponse,
)
from odp_api.dependencies import AgentGatewayServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["agent-gateway"],
    responses=ERROR_RESPONSES,
)


@router.post(
    "/projects/{project_id}/agent-gateway/clients",
    response_model=GatewayRegisterResponse,
)
def register_client(
    project_id: UUID,
    payload: GatewayRegisterRequest,
    principal: PrincipalDep,
    service: AgentGatewayServiceDep,
) -> GatewayRegisterResponse:
    return GatewayRegisterResponse(
        **service.register(project_id, payload.name, payload.allowed_tools, principal)
    )


@router.get(
    "/projects/{project_id}/agent-gateway/clients",
    response_model=GatewayClientListResponse,
)
def list_clients(
    project_id: UUID,
    principal: PrincipalDep,
    service: AgentGatewayServiceDep,
) -> GatewayClientListResponse:
    return GatewayClientListResponse(
        items=[GatewayClientResponse(**item) for item in service.list_clients(project_id, principal)]
    )


@router.post("/projects/{project_id}/agent-gateway/invoke")
def invoke_tool(
    project_id: UUID,
    payload: GatewayInvokeRequest,
    service: AgentGatewayServiceDep,
) -> dict[str, object]:
    return service.invoke(
        project_id,
        payload.client_id,
        payload.secret,
        payload.tool,
        payload.arguments,
    )
