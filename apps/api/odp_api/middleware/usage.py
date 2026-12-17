"""Meter API requests against a tenant's configured monthly quota."""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from starlette.middleware.base import BaseHTTPMiddleware

from odp_core.ids import uuid7
from odp_db.models import Project
from odp_db.session import SessionLocal
from odp_db.usage_service import UsageQuotaExceeded, UsageService

_PROJECT_RE = re.compile(r"^/api/v1/projects/([0-9a-fA-F-]{36})")
_TENANT_RE = re.compile(r"^/api/v1/tenants/([0-9a-fA-F-]{36})")


class UsageMiddleware(BaseHTTPMiddleware):
    """Count API calls only for tenants with an explicit api_requests quota."""

    def __init__(self, app) -> None:  # noqa: ANN001
        super().__init__(app)
        self._project_tenants: dict[uuid.UUID, uuid.UUID] = {}

    def _tenant_id(self, path: str, session) -> uuid.UUID | None:
        match = _TENANT_RE.match(path)
        if match:
            return uuid.UUID(match.group(1))
        match = _PROJECT_RE.match(path)
        if not match:
            return None
        project_id = uuid.UUID(match.group(1))
        tenant_id = self._project_tenants.get(project_id)
        if tenant_id is None:
            tenant_id = session.scalar(
                select(Project.tenant_id).where(Project.id == project_id)
            )
            if tenant_id is None:
                return None
            self._project_tenants[project_id] = tenant_id
        return tenant_id

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if not request.url.path.startswith("/api/v1/"):
            return await call_next(request)
        session = SessionLocal()
        try:
            tenant_id = self._tenant_id(request.url.path, session)
            if tenant_id is not None:
                UsageService(session).meter(tenant_id, "api_requests")
                session.commit()
        except UsageQuotaExceeded as exc:
            session.rollback()
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "error": {
                        "code": exc.code,
                        "message": str(exc),
                        "details": exc.details,
                        "requestId": str(uuid7()),
                    }
                },
                headers={"Retry-After": "3600"},
            )
        except Exception:  # metering must never break an otherwise valid request
            session.rollback()
        finally:
            session.close()
        return await call_next(request)
