"""Tenant custom domains used to build absolute workspace links (stage C).

Verification is a governed two-step flow: an owner/admin registers a host and
receives a token, places it as a TXT record out of band, then confirms the
token through the API. The platform makes no outbound DNS/HTTP request (the
private-deployment boundary forbids arbitrary external network access). Only
verified domains are used to build absolute links.
"""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, Tenant, TenantDomain

_DOMAIN = re.compile(
    r"^(?=.{1,255}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


class TenantDomainError(ValueError):
    code = "TENANT_DOMAIN_ERROR"
    status_code = 400

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class TenantDomainNotFound(TenantDomainError):
    code = "TENANT_DOMAIN_NOT_FOUND"
    status_code = 404


def verified_domain(session: Session, tenant_id: uuid.UUID) -> str | None:
    row = session.scalar(
        select(TenantDomain).where(
            TenantDomain.tenant_id == tenant_id,
            TenantDomain.status == "verified",
        )
    )
    return f"https://{row.domain}" if row is not None else None


class TenantDomainService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _tenant(self, tenant_id: uuid.UUID) -> Tenant:
        tenant = self.session.get(Tenant, tenant_id)
        if tenant is None:
            raise TenantDomainNotFound(f"tenant not found: {tenant_id}")
        return tenant

    def _view(self, row: TenantDomain) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "domain": row.domain,
            "status": row.status,
            "verificationToken": row.verification_token if row.status == "pending" else None,
            "verifiedAt": row.verified_at.isoformat() if row.verified_at else None,
            "createdBy": row.created_by,
        }

    def list_domains(self, tenant_id: uuid.UUID, principal: Principal) -> tuple[dict[str, Any], ...]:
        require_role(principal, MANAGER_ROLES)
        self._tenant(tenant_id)
        rows = self.session.scalars(
            select(TenantDomain)
            .where(TenantDomain.tenant_id == tenant_id)
            .order_by(TenantDomain.domain)
        ).all()
        return tuple(self._view(row) for row in rows)

    def add_domain(
        self, tenant_id: uuid.UUID, domain: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        tenant = self._tenant(tenant_id)
        normalized = (domain or "").strip().lower().rstrip(".")
        if not _DOMAIN.fullmatch(normalized):
            raise TenantDomainError(
                "domain must be a bare hostname with at least one dot",
                [{"field": "domain"}],
            )
        row = TenantDomain(
            id=uuid7(),
            tenant_id=tenant.id,
            domain=normalized,
            status="pending",
            verification_token=secrets.token_hex(16),
            created_by=principal.subject,
        )
        self.session.add(row)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise TenantDomainError("domain is already registered", [{"field": "domain"}]) from exc
        self._audit(tenant, principal, "tenant_domain.added", row)
        return self._view(row)

    def verify_domain(
        self, tenant_id: uuid.UUID, domain_id: uuid.UUID, token: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        tenant = self._tenant(tenant_id)
        row = self.session.scalar(
            select(TenantDomain).where(
                TenantDomain.id == domain_id,
                TenantDomain.tenant_id == tenant.id,
            )
        )
        if row is None:
            raise TenantDomainNotFound(f"domain not found: {domain_id}")
        if row.status == "verified":
            return self._view(row)
        if not isinstance(token, str) or not secrets.compare_digest(token, row.verification_token):
            raise TenantDomainError("verification token does not match")
        row.status = "verified"
        row.verified_at = datetime.now(UTC)
        self.session.commit()
        self._audit(tenant, principal, "tenant_domain.verified", row)
        return self._view(row)

    def _audit(
        self, tenant: Tenant, principal: Principal, event_type: str, row: TenantDomain
    ) -> None:
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=tenant.id,
                actor_type=(
                    principal.actor_type.value
                    if hasattr(principal.actor_type, "value")
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="tenant_domain",
                resource_id=str(row.id),
                after={"domain": row.domain, "status": row.status},
            )
        )
        self.session.commit()
