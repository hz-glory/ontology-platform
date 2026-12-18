"""Governed entry point for external MCP agents (E6).

External clients are registered per project with a one-time secret and an
explicit tool allowlist. All calls are audited and counted for usage
visibility. Gateway clients act with read-only member permissions; write tools
and actions remain available through the human/API-key paths with their own
scopes and approvals.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, ActorType, Role
from odp_core.ids import uuid7
from odp_db.mcp_runtime import McpRuntime, McpToolFailure
from odp_db.models import AgentGatewayClient, AuditEvent, Project

CALL_EVENT = "mcp.gateway_call"


class GatewayError(ValueError):
    code = "AGENT_GATEWAY_ERROR"
    status_code = 400

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code or self.status_code


class GatewayUnauthorized(GatewayError):
    code = "AGENT_GATEWAY_UNAUTHORIZED"
    status_code = 401


class GatewayForbidden(GatewayError):
    code = "AGENT_GATEWAY_FORBIDDEN"
    status_code = 403


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


class AgentGatewayService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        project = self.session.scalar(select(Project).where(Project.id == project_id))
        if project is None or (principal.tenant_id and project.tenant_id != principal.tenant_id):
            raise GatewayError("project not found", 404)
        return project

    def register(
        self,
        project_id: uuid.UUID,
        name: str,
        allowed_tools: list[str],
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        project = self._project(project_id, principal)
        if not name.strip() or not isinstance(allowed_tools, list) or not allowed_tools:
            raise GatewayError("name and allowedTools are required")
        secret = secrets.token_urlsafe(32)
        row = AgentGatewayClient(
            id=uuid7(),
            tenant_id=project.tenant_id,
            project_id=project.id,
            name=name.strip(),
            secret_hash=_hash(secret),
            allowed_tools=[str(tool) for tool in allowed_tools],
            status="active",
            created_by=principal.subject,
        )
        self.session.add(row)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=(
                    principal.actor_type.value
                    if hasattr(principal.actor_type, "value")
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type="agent_gateway.registered",
                resource_type="agent_gateway_client",
                resource_id=str(row.id),
                after={"name": row.name, "allowedTools": row.allowed_tools},
            )
        )
        self.session.commit()
        return {
            "clientId": str(row.id),
            "name": row.name,
            "secret": secret,
            "allowedTools": row.allowed_tools,
            "status": row.status,
        }

    def list_clients(
        self, project_id: uuid.UUID, principal: Principal
    ) -> tuple[dict[str, Any], ...]:
        project = self._project(project_id, principal)
        rows = self.session.scalars(
            select(AgentGatewayClient).where(AgentGatewayClient.project_id == project.id)
        ).all()
        events = self.session.scalars(
            select(AuditEvent).where(
                AuditEvent.project_id == project.id, AuditEvent.event_type == CALL_EVENT
            )
        ).all()
        counts: Counter[str] = Counter()
        by_tool: dict[str, Counter[str]] = {}
        for event in events:
            metadata = event.event_metadata or {}
            client_id = str(metadata.get("clientId") or "")
            tool = str(metadata.get("tool") or "")
            counts[client_id] += 1
            by_tool.setdefault(client_id, Counter())[tool] += 1
        return tuple(
            {
                "clientId": str(row.id),
                "name": row.name,
                "allowedTools": row.allowed_tools,
                "status": row.status,
                "createdBy": row.created_by,
                "lastUsedAt": row.last_used_at.isoformat() if row.last_used_at else None,
                "calls": counts.get(str(row.id), 0),
                "byTool": dict(by_tool.get(str(row.id), {})),
            }
            for row in rows
        )

    def _client(self, project_id: uuid.UUID, client_id: uuid.UUID) -> AgentGatewayClient:
        row = self.session.get(AgentGatewayClient, client_id)
        if row is None or row.project_id != project_id:
            raise GatewayUnauthorized("unknown gateway client")
        return row

    def invoke(
        self,
        project_id: uuid.UUID,
        client_id: uuid.UUID,
        secret: str,
        tool: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        client = self._client(project_id, client_id)
        if client.status != "active" or not secrets.compare_digest(
            hashlib.sha256(secret.encode("utf-8")).hexdigest(), client.secret_hash
        ):
            raise GatewayUnauthorized("invalid gateway secret or inactive client")
        if tool not in client.allowed_tools:
            raise GatewayForbidden(f"tool is not allowed for this client: {tool}")

        project = self.session.get(Project, project_id)
        if project is None:
            raise GatewayError("project not found", 404)
        principal = Principal(
            subject=f"gateway:{client.name}",
            actor_type=ActorType.API_KEY,
            roles=frozenset({Role.VIEWER}),
            tenant_id=project.tenant_id,
            is_development=False,
        )
        try:
            result = McpRuntime(self.session).call_tool(project_id, tool, arguments, principal)
        except McpToolFailure as exc:
            raise GatewayError(str(exc), 400) from exc
        client.last_used_at = datetime.now(UTC)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=ActorType.API_KEY.value,
                actor_id=None,
                event_type=CALL_EVENT,
                resource_type="agent_gateway_client",
                resource_id=str(client.id),
                event_metadata={"clientId": str(client.id), "tool": tool},
            )
        )
        self.session.commit()
        return result
