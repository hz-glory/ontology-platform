"""Per-tenant audit retention policies and guarded pruning (P1-9c).

Audit events stay append-only for ordinary clients: the database trigger only
permits DELETE when the transaction-local ``odp.audit_prune`` flag is set by
this service, after the tenant owner has explicitly configured a window and
no legal hold is active.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, ActorType, Role
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, AuditRetentionPolicy
from odp_db.ontology_service import OntologyServiceError
from odp_db.tenant_service import TenantNotFound

DEFAULT_RETENTION_DAYS = 365
MAX_RETENTION_DAYS = 3650


class AuditRetentionError(OntologyServiceError):
    """Base error for retention policy operations."""


class InvalidRetentionPolicy(AuditRetentionError):
    code = "INVALID_RETENTION_POLICY"
    status_code = 422

    def __init__(self, message: str) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class RetentionPolicyView:
    tenant_id: uuid.UUID
    retention_days: int
    legal_hold: bool
    updated_by: str
    configured: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


def _isoformat(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class AuditRetentionService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # API-side operations
    # ------------------------------------------------------------------

    def get_policy(self, tenant_id: uuid.UUID) -> RetentionPolicyView:
        row = self.session.scalar(
            select(AuditRetentionPolicy).where(AuditRetentionPolicy.tenant_id == tenant_id)
        )
        return self._view(row, tenant_id)

    def upsert_policy(
        self,
        tenant_id: uuid.UUID,
        retention_days: int,
        legal_hold: bool,
        principal: Principal,
    ) -> RetentionPolicyView:
        require_role(principal, MANAGER_ROLES)
        if not principal.is_development and principal.tenant_id != tenant_id:
            raise TenantNotFound("tenant not found")
        if retention_days < 0 or retention_days > MAX_RETENTION_DAYS:
            raise InvalidRetentionPolicy(
                f"retentionDays must be between 0 and {MAX_RETENTION_DAYS}"
            )
        row = self.session.scalar(
            select(AuditRetentionPolicy).where(AuditRetentionPolicy.tenant_id == tenant_id)
        )
        if row is None:
            row = AuditRetentionPolicy(tenant_id=tenant_id)
            self.session.add(row)
        row.retention_days = retention_days
        row.legal_hold = legal_hold
        row.updated_by = str(principal.actor_id or principal.subject)
        self.session.flush()
        self._audit(
            tenant_id,
            principal,
            "audit.retention_policy_updated",
            {
                "retentionDays": retention_days,
                "legalHold": legal_hold,
            },
        )
        self.session.commit()
        return self._view(row, tenant_id)

    def preview(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        policy = self.get_policy(tenant_id)
        cutoff = self._cutoff(policy)
        expired = 0
        if cutoff is not None:
            expired = int(
                self.session.scalar(
                    select(func.count())
                    .select_from(AuditEvent)
                    .where(
                        AuditEvent.tenant_id == tenant_id,
                        AuditEvent.created_at < cutoff,
                    )
                )
                or 0
            )
        return {
            "tenantId": str(tenant_id),
            "retentionDays": policy.retention_days,
            "legalHold": policy.legal_hold,
            "configured": policy.configured,
            "expiredEvents": expired,
            "cutoff": _isoformat(cutoff),
        }

    def prune(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        if not principal.is_development and principal.tenant_id != tenant_id:
            raise TenantNotFound("tenant not found")
        preview = self.preview(tenant_id)
        if dry_run:
            return {**preview, "deleted": 0, "dryRun": True}
        if not preview["configured"]:
            raise InvalidRetentionPolicy("save a retention policy before pruning")
        if preview["cutoff"] is None:
            return {**preview, "deleted": 0, "skipped": "disabled"}
        if preview["legalHold"]:
            return {**preview, "deleted": 0, "skipped": "legal_hold"}

        cutoff = datetime.fromisoformat(str(preview["cutoff"]).replace("Z", "+00:00"))
        self.session.execute(text("SELECT set_config('odp.audit_prune', 'on', true)"))
        try:
            result = self.session.execute(
                delete(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_id,
                    AuditEvent.created_at < cutoff,
                )
            )
            deleted = int(getattr(result, "rowcount", 0) or 0)
            self.session.execute(text("SELECT set_config('odp.audit_prune', 'off', true)"))
        except Exception:
            self.session.rollback()
            raise

        self._audit(
            tenant_id,
            principal,
            "audit.retention_pruned",
            {"deleted": deleted, "cutoff": preview["cutoff"]},
        )
        self.session.commit()
        return {**preview, "deleted": deleted, "dryRun": False}

    # ------------------------------------------------------------------
    # Worker sweep
    # ------------------------------------------------------------------

    def prune_all(self) -> list[dict[str, Any]]:
        """Prune all explicitly configured tenants; returns one result per tenant."""

        policies = self.session.scalars(
            select(AuditRetentionPolicy).where(
                AuditRetentionPolicy.legal_hold.is_(False),
                AuditRetentionPolicy.retention_days > 0,
            )
        ).all()
        results: list[dict[str, Any]] = []
        for policy in policies:
            results.append(self.prune(policy.tenant_id, _retention_principal()))
        return results

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _view(row: AuditRetentionPolicy | None, tenant_id: uuid.UUID) -> RetentionPolicyView:
        if row is None:
            return RetentionPolicyView(
                tenant_id=tenant_id,
                retention_days=DEFAULT_RETENTION_DAYS,
                legal_hold=False,
                updated_by="",
                configured=False,
            )
        return RetentionPolicyView(
            tenant_id=row.tenant_id,
            retention_days=row.retention_days,
            legal_hold=row.legal_hold,
            updated_by=row.updated_by,
            configured=True,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _cutoff(policy: RetentionPolicyView) -> datetime | None:
        if policy.retention_days <= 0:
            return None
        return datetime.now(UTC) - timedelta(days=policy.retention_days)

    def _audit(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        event_type: str,
        metadata: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=tenant_id,
                actor_type=(
                    principal.actor_type.value
                    if isinstance(principal.actor_type, ActorType)
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="audit_retention",
                resource_id=str(tenant_id),
                event_metadata=metadata,
            )
        )


def _retention_principal() -> Principal:
    """System principal used by the periodic sweep."""

    return Principal(
        subject="system:audit-retention",
        actor_type=ActorType.SYSTEM,
        roles=frozenset({Role.OWNER}),
        is_development=True,
    )


def sweep_audit_retention() -> dict[str, Any]:
    """Worker entry point: open a session and prune configured tenants."""

    from odp_db.session import SessionLocal

    with SessionLocal() as session:
        results = AuditRetentionService(session).prune_all()
    deleted = sum(int(result.get("deleted", 0)) for result in results)
    return {"tenants": len(results), "deleted": deleted}
