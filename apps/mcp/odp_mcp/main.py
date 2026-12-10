"""ODP MCP service: discovery document and stateless Streamable HTTP JSON-RPC."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Annotated, Any

import uvicorn
from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response, status
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy.orm import Session

from odp_core.auth import (
    AuthenticationError,
    AuthorizationError,
    Principal,
    current_principal,
    get_development_principal,
)
from odp_core.ids import uuid7
from odp_core.logging import configure_logging
from odp_core.settings import Settings, get_settings
from odp_db.api_key_service import ApiKeyService, ApiKeyServiceError
from odp_db.auth_service import AuthService, AuthServiceError
from odp_db.mcp_runtime import McpRuntime, ScopedMcpRuntime
from odp_db.session import check_database, get_session
from odp_mcp.middleware import RequestIdMiddleware
from odp_mcp.protocol import (
    INVALID_PARAMS,
    ProtocolOptions,
    handle_payload,
    parse_error,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["mcp"])

SessionDep = Annotated[Session, Depends(get_session)]


def get_runtime_settings() -> Settings:
    """Settings injection point (tests override this for AUTH_MODE=jwt)."""

    return get_settings()


SettingsDep = Annotated[Settings, Depends(get_runtime_settings)]


def get_principal(
    session: SessionDep,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Principal:
    """Resolve the caller behind the MCP boundary.

    ``dev`` keeps the explicit development owner; ``jwt`` accepts either an
    ``X-API-Key`` tenant key (scope-mapped roles) or a human session bearer.
    """

    if settings.auth_mode == "dev":
        return get_development_principal(settings=settings)
    if settings.auth_mode == "jwt":
        if x_api_key:
            if authorization and authorization.startswith("Bearer "):
                raise AuthenticationError(
                    "use either Authorization bearer or X-API-Key, not both",
                    code="AUTH_REQUIRED",
                )
            return ApiKeyService(session).resolve_api_key(x_api_key)
        return AuthService(session, settings=settings).require_bearer_principal(authorization)
    return current_principal()


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def get_mcp_runtime(session: SessionDep) -> McpRuntime:
    return McpRuntime(session)


RuntimeDep = Annotated[McpRuntime, Depends(get_mcp_runtime)]


@router.get("/healthz")
def healthz() -> dict[str, str]:
    settings = get_settings()
    return {"status": "ok", "service": settings.service_name, "version": settings.version}


@router.get("/readyz")
def readyz(response: Response) -> dict[str, object]:
    try:
        check_database()
    except Exception:
        logger.exception("readiness.database_unavailable")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "error",
            "service": get_settings().service_name,
            "checks": {"database": "error"},
        }
    return {
        "status": "ok",
        "service": get_settings().service_name,
        "checks": {"database": "ok"},
    }


@router.post("/mcp")
async def mcp_endpoint(
    request: Request,
    principal: PrincipalDep,
    runtime: RuntimeDep,
    project_id_header: Annotated[str | None, Header(alias="X-Project-Id")] = None,
) -> Response:
    """Handle one JSON-RPC message or batch over the Streamable HTTP transport."""

    settings = get_settings()
    request_id = getattr(request.state, "request_id", None) or str(uuid7())
    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        return JSONResponse(status_code=200, content=parse_error(request_id))

    project_id, problem = _resolve_project(project_id_header, settings.mcp_default_project_id)
    if problem is not None:
        return JSONResponse(status_code=200, content=problem)

    scoped: ScopedMcpRuntime | None = None
    if project_id is not None:
        scoped = ScopedMcpRuntime(runtime, project_id, principal)

    response = handle_payload(
        payload,
        scoped=scoped,
        options=ProtocolOptions(
            server_name="odp-mcp",
            server_version=settings.version,
        ),
        request_id=request_id,
    )
    if response is None:
        return Response(status_code=status.HTTP_202_ACCEPTED)
    return JSONResponse(status_code=200, content=response)


@router.get("/mcp")
def mcp_get() -> JSONResponse:
    """SSE streaming is not used; agents must POST JSON-RPC messages."""

    return JSONResponse(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        content={
            "error": {
                "code": "METHOD_NOT_ALLOWED",
                "message": "MCP uses POST with JSON-RPC 2.0; this endpoint is stateless.",
            }
        },
    )


@router.get("/llms.txt", response_class=PlainTextResponse)
def llms_txt() -> str:
    settings = get_settings()
    return _llms_document(settings.mcp_public_url)


def _resolve_project(
    header_value: str | None,
    default_value: str,
) -> tuple[uuid.UUID | None, dict[str, Any] | None]:
    raw = (header_value or default_value or "").strip()
    if not raw:
        return None, None
    try:
        return uuid.UUID(raw), None
    except ValueError:
        return None, {
            "jsonrpc": "2.0",
            "id": None,
            "error": {
                "code": INVALID_PARAMS,
                "message": "X-Project-Id must be a UUID",
                "data": {"code": "INVALID_PROJECT", "header": "X-Project-Id"},
            },
        }


def _llms_document(endpoint: str) -> str:
    tools = [
        ("list_object_types", "List published object types."),
        ("describe_object_type", "Describe properties, links, and actions for one type."),
        ("query_objects", "Search and filter object instances."),
        ("semantic_search", "Vector search over indexed objects (falls back to query_objects)."),
        ("get_object", "Fetch one object by primary key."),
        ("list_links", "List linked objects for an instance."),
        ("list_actions", "List action contracts and MCP tool names."),
        ("describe_action", "Return an action's parameter schema and governance."),
        ("get_action_execution", "Read an action execution record."),
        ("list_audit_events", "Read audit events for an object."),
    ]
    write_tools = [
        ("create_object", "Create one object instance (requires write/data:write scope)."),
        ("update_object", "Update one object instance with optimistic locking."),
    ]
    lines = [
        "# ODP MCP",
        "",
        "ODP publishes a project ontology as MCP tools: read tools for objects, "
        "links, actions, and audit, write tools for data entry, plus one action "
        "tool per enabled action projection.",
        "",
        f"Endpoint: {endpoint}",
        "Transport: Streamable HTTP, JSON-RPC 2.0 POST, JSON responses.",
        "Project scope: X-Project-Id header (UUID).",
        "",
        "## Authentication",
        "",
        "- Production (AUTH_MODE=jwt): send `X-API-Key: odp_...` with a tenant API "
        "key created in Settings → 开发者, or `Authorization: Bearer <session token>` "
        "for a human session.",
        "- Development (AUTH_MODE=dev): requests resolve to the development owner; "
        "no credential is required.",
        "- Key scopes map to roles: `read` (viewer), `write` (operator), "
        "`data:write` (object data entry only). Revocation takes effect immediately.",
        "",
        "## Methods",
        "",
        "- initialize",
        "- ping",
        "- tools/list",
        "- tools/call",
        "",
        "## Read tools",
        "",
    ]
    lines.extend(f"- {name}: {description}" for name, description in tools)
    lines.extend(
        [
            "",
            "## Write tools",
            "",
        ]
    )
    lines.extend(f"- {name}: {description}" for name, description in write_tools)
    lines.extend(
        [
            "",
            "## Builder profile tools",
            "",
            "- get_ontology_draft: Read the editable draft pack and revision.",
            "- update_ontology_draft: Replace the draft with a complete pack (optimistic revision).",
            "- validate_ontology_draft: Schema/semantic/publish-compatibility validation.",
            "- diff_ontology_draft: Diff the draft against the latest published version.",
            "- submit_publish_proposal: Submit the draft for a human owner/admin review.",
            "- list_publish_proposals: List proposal statuses.",
            "",
            "Builder tools are listed only for builders or an active "
            "`ontology:write_draft` support grant, or an API Key with the "
            "`ontology:write` scope. There is deliberately no "
            "`publish` tool: the agent can propose changes but cannot publish them.",
            "",
            "Write tools are listed only when the caller's roles allow object writes. "
            "Both require `idempotencyKey`; `update_object` also requires "
            "`primaryKey` and `expectedRevision`.",
            "",
            "## Action tools",
            "",
            "Actions with `projections.mcp.enabled: true` are exposed under their "
            "`toolName`. Every action call requires `idempotencyKey`; replaying the "
            "same key returns the original execution. When an action requires human "
            "approval the call returns `proposal: true` and `pending_approval`; an "
            "approver then completes it through the API. Action calls write an "
            "`mcp.tool_called` audit event.",
            "",
            "## Example",
            "",
            "curl -s http://localhost:8001/mcp \\",
            "  -H 'Content-Type: application/json' \\",
            "  -H 'X-Project-Id: <project-id>' \\",
            "  -H 'X-API-Key: odp_...' \\",
            '  -d \'{"jsonrpc":"2.0","id":1,"method":"tools/call",'
            '"params":{"name":"query_objects","arguments":{"objectType":"WorkOrder",'
            '"limit":5}}}\'',
            "",
            "Discovery: GET /api/v1/projects/{project_id}/mcp/tools on the API service.",
            "OpenAPI: GET /openapi.json on the API service.",
            "",
        ]
    )
    return "\n".join(lines)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.service_name, settings.log_level)

    app = FastAPI(
        title="ODP Core MCP",
        version=settings.version,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
    )
    app.add_middleware(RequestIdMiddleware)
    app.include_router(router)
    app.add_exception_handler(AuthenticationError, _authentication_error_handler)
    app.add_exception_handler(AuthorizationError, _authorization_error_handler)
    app.add_exception_handler(ApiKeyServiceError, _credential_error_handler)
    app.add_exception_handler(AuthServiceError, _credential_error_handler)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "service": settings.service_name,
            "version": settings.version,
            "health": "/healthz",
            "ready": "/readyz",
            "mcp": "/mcp",
            "llms": "/llms.txt",
        }

    return app


async def _authentication_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AuthenticationError)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "requestId": getattr(request.state, "request_id", ""),
            }
        },
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _authorization_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AuthorizationError)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "requestId": getattr(request.state, "request_id", ""),
            }
        },
    )


async def _credential_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, (AuthServiceError, ApiKeyServiceError))
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
                "requestId": getattr(request.state, "request_id", ""),
            }
        },
    )


app = create_app()


def run() -> None:
    settings = get_settings()
    uvicorn.run(
        "odp_mcp.main:app",
        host="0.0.0.0",
        port=8001,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    run()
