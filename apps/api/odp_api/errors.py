"""Uniform API error envelope and exception handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from odp_api.schemas import ApiModel
from odp_core.auth import AuthenticationError, AuthorizationError
from odp_core.i18n import locale_from_header, translate_error
from odp_core.ids import uuid7
from odp_db.action_log_object_service import ActionLogNotFound
from odp_db.agent_gateway_service import GatewayError
from odp_db.api_key_service import ApiKeyServiceError
from odp_db.auth_service import AuthServiceError
from odp_db.automation_service import AutomationDisabled, AutomationNotFound
from odp_db.data_residency_service import DataResidencyError, DataResidencyViolation
from odp_db.external_config_service import ExternalConfigError
from odp_db.knowledge_page_service import KnowledgePageError
from odp_db.multi_source_view_service import MultiSourceViewNotFound
from odp_db.notification_service import NotificationServiceError
from odp_db.object_comment_service import InvalidComment
from odp_db.object_explorer_service import ExplorerPanelNotFound
from odp_db.object_history_service import ObjectHistoryError
from odp_db.object_inline_edit_service import InlineEditInvalid
from odp_db.ontology_exchange_service import ExchangeError
from odp_db.ontology_service import OntologyServiceError
from odp_db.resource_version_service import ResourceVersionError
from odp_db.revert_service import RevertServiceError
from odp_db.saml_service import SamlError
from odp_db.scim_service import ScimError
from odp_db.sdk_service import SdkVersionNotFound
from odp_db.support_grant_service import SupportGrantError
from odp_db.tenant_domain_service import TenantDomainError
from odp_db.usage_service import UsageError, UsageQuotaExceeded
from odp_db.webhook_service import WebhookServiceError

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """An expected API error that is not owned by a domain service."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: list[dict[str, Any]] | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or []
        self.hint = hint


class ErrorBody(ApiModel):
    code: str
    message: str
    details: list[dict[str, Any]] = Field(default_factory=list)
    request_id: str
    hint: str | None = None


class ErrorEnvelope(ApiModel):
    error: ErrorBody


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorEnvelope, "description": "Invalid request or If-Match header"},
    401: {"model": ErrorEnvelope, "description": "Authentication required"},
    403: {"model": ErrorEnvelope, "description": "Insufficient role or scope"},
    404: {"model": ErrorEnvelope, "description": "Resource not found"},
    409: {"model": ErrorEnvelope, "description": "Revision or resource conflict"},
    422: {"model": ErrorEnvelope, "description": "Ontology validation failed"},
    500: {"model": ErrorEnvelope, "description": "Unexpected server error"},
}


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(AuthenticationError, authentication_error_handler)
    app.add_exception_handler(AuthorizationError, authorization_error_handler)
    app.add_exception_handler(AuthServiceError, auth_service_error_handler)
    app.add_exception_handler(ApiKeyServiceError, auth_service_error_handler)
    app.add_exception_handler(OntologyServiceError, ontology_service_error_handler)
    app.add_exception_handler(ActionLogNotFound, domain_error_handler)
    app.add_exception_handler(SdkVersionNotFound, domain_error_handler)
    app.add_exception_handler(ExplorerPanelNotFound, domain_error_handler)
    app.add_exception_handler(InvalidComment, comment_error_handler)
    app.add_exception_handler(InlineEditInvalid, comment_error_handler)
    app.add_exception_handler(ResourceVersionError, resource_version_error_handler)
    app.add_exception_handler(ObjectHistoryError, resource_version_error_handler)
    app.add_exception_handler(ExternalConfigError, resource_version_error_handler)
    app.add_exception_handler(UsageQuotaExceeded, usage_error_handler)
    app.add_exception_handler(UsageError, usage_error_handler)
    app.add_exception_handler(TenantDomainError, resource_version_error_handler)
    app.add_exception_handler(DataResidencyViolation, usage_error_handler)
    app.add_exception_handler(DataResidencyError, usage_error_handler)
    app.add_exception_handler(KnowledgePageError, resource_version_error_handler)
    app.add_exception_handler(ExchangeError, resource_version_error_handler)
    app.add_exception_handler(GatewayError, usage_error_handler)
    app.add_exception_handler(MultiSourceViewNotFound, domain_error_handler)
    app.add_exception_handler(AutomationNotFound, domain_error_handler)
    app.add_exception_handler(AutomationDisabled, domain_error_handler)
    app.add_exception_handler(RevertServiceError, revert_service_error_handler)
    app.add_exception_handler(NotificationServiceError, notification_error_handler)
    app.add_exception_handler(SupportGrantError, support_grant_error_handler)
    app.add_exception_handler(WebhookServiceError, webhook_error_handler)
    app.add_exception_handler(ScimError, scim_error_handler)
    app.add_exception_handler(SamlError, saml_error_handler)
    app.add_exception_handler(RequestValidationError, request_validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        hint=exc.hint,
    )


async def authentication_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AuthenticationError)
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def authorization_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AuthorizationError)
    details: list[dict[str, Any]] = [{"requiredRoles": list(exc.required_roles)}]
    scope_error = getattr(exc, "required_scopes", None)
    if scope_error:
        details.append({"requiredScopes": list(scope_error)})
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=details,
    )


async def comment_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return _error_response(
        request,
        status_code=400,
        code=getattr(exc, "code", "INVALID_COMMENT"),
        message=str(exc),
        details=getattr(exc, "details", []),
    )


async def usage_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return _error_response(
        request,
        status_code=getattr(exc, "status_code", 400),
        code=getattr(exc, "code", "USAGE_QUOTA_INVALID"),
        message=str(exc),
        details=getattr(exc, "details", []),
    )


async def resource_version_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return _error_response(
        request,
        status_code=getattr(exc, "status_code", 400),
        code=getattr(exc, "code", "RESOURCE_VERSION_ERROR"),
        message=str(exc),
        details=getattr(exc, "details", []),
    )


async def domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return _error_response(
        request,
        status_code=getattr(exc, "status_code", 400),
        code=getattr(exc, "code", "DOMAIN_ERROR"),
        message=str(exc),
    )


async def ontology_service_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, OntologyServiceError)
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )


async def revert_service_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RevertServiceError)
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )


async def notification_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, NotificationServiceError)
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )


async def auth_service_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, (AuthServiceError, ApiKeyServiceError))
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )


async def support_grant_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, SupportGrantError)
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=str(exc),
        details=exc.details,
    )


async def webhook_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, WebhookServiceError)
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )


async def scim_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ScimError)
    return JSONResponse(
        status_code=exc.status,
        content={
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:Error"],
            "detail": exc.detail,
            "scimType": exc.scim_type,
            "status": str(exc.status),
        },
    )


async def saml_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, SamlError)
    return _error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
    )


async def request_validation_error_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    details = [
        {
            "path": ".".join(str(part) for part in error.get("loc", ())),
            "message": str(error.get("msg", "invalid value")),
            "type": str(error.get("type", "validation_error")),
        }
        for error in exc.errors()
    ]
    return _error_response(
        request,
        status_code=400,
        code="INVALID_REQUEST",
        message="Request validation failed",
        details=details,
    )


async def http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = {
        404: "NOT_FOUND",
        405: "METHOD_NOT_ALLOWED",
    }.get(exc.status_code, "HTTP_ERROR")
    return _error_response(
        request,
        status_code=exc.status_code,
        code=code,
        message=str(exc.detail),
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = _request_id(request)
    logger.exception("api.unhandled_error request_id=%s", request_id, exc_info=exc)
    return _error_response(
        request,
        status_code=500,
        code="INTERNAL_ERROR",
        message="An unexpected error occurred",
    )


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
    hint: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    locale = locale_from_header(request.headers.get("accept-language"))
    body = ErrorEnvelope(
        error=ErrorBody(
            code=code,
            message=translate_error(code, message, locale),
            details=details or [],
            request_id=_request_id(request),
            hint=hint,
        )
    )
    response_headers = dict(headers or {})
    response_headers["X-Locale"] = locale
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(by_alias=True, exclude_none=True),
        headers=response_headers,
    )


def _request_id(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    if isinstance(request_id, str) and request_id:
        return request_id
    incoming = request.headers.get("X-Request-Id")
    if incoming:
        return incoming
    return str(uuid7())
