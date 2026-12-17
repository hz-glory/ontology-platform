"""Monthly usage metering and quota enforcement per tenant (stage C).

No counters are written for tenants without a quota, so enabling metering is
explicit and the default behaviour is unchanged. Payment providers, invoicing
and marketplace are deliberately out of scope.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, Tenant, UsageCounter, UsageQuota

METRICS = ("api_requests", "object_writes", "action_executions", "semantic_searches")


class UsageQuotaExceeded(Exception):
    code = "USAGE_QUOTA_EXCEEDED"
    status_code = 429

    def __init__(self, metric: str, limit: int, period: str) -> None:
        super().__init__(f"usage quota exceeded for {metric} in {period} (limit {limit})")
        self.details = [{"metric": metric}, {"limit": limit}, {"period": period}]


class UsageError(ValueError):
    code = "USAGE_QUOTA_INVALID"
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def current_period(now: datetime | None = None) -> str:
    value = now or datetime.now(UTC)
    return f"{value.year:04d}-{value.month:02d}"


class UsageService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _tenant(self, tenant_id: uuid.UUID) -> Tenant:
        tenant = self.session.get(Tenant, tenant_id)
        if tenant is None:
            raise UsageError(f"tenant not found: {tenant_id}")
        return tenant

    def get_quota(self, tenant_id: uuid.UUID) -> UsageQuota | None:
        return self.session.get(UsageQuota, tenant_id)

    def set_quota(
        self,
        tenant_id: uuid.UUID,
        limits: dict[str, Any],
        principal: Principal,
        *,
        enforcement: bool = True,
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        tenant = self._tenant(tenant_id)
        if not isinstance(limits, dict):
            raise UsageError("limits must be an object")
        normalized: dict[str, int] = {}
        for metric, value in limits.items():
            if metric not in METRICS:
                raise UsageError(f"unknown usage metric: {metric}")
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise UsageError(f"limit for {metric} must be a non-negative integer")
            normalized[metric] = value
        row = self.session.get(UsageQuota, tenant.id)
        if row is None:
            row = UsageQuota(
                tenant_id=tenant.id,
                limits_json=normalized,
                enforcement=enforcement,
                updated_by=principal.subject,
            )
            self.session.add(row)
        else:
            row.limits_json = normalized
            row.enforcement = enforcement
            row.updated_by = principal.subject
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
                event_type="tenant.usage_quota_updated",
                resource_type="tenant",
                resource_id=str(tenant.id),
                after={"limits": normalized, "enforcement": enforcement},
            )
        )
        self.session.commit()
        return self._quota_view(row)

    def _quota_view(self, row: UsageQuota) -> dict[str, Any]:
        return {
            "tenantId": str(row.tenant_id),
            "limits": dict(row.limits_json),
            "enforcement": row.enforcement,
            "updatedBy": row.updated_by,
            "updatedAt": row.updated_at.isoformat(),
        }

    def get_quota_view(self, tenant_id: uuid.UUID, principal: Principal) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        self._tenant(tenant_id)
        row = self.get_quota(tenant_id)
        if row is None:
            return {
                "tenantId": str(tenant_id),
                "limits": {},
                "enforcement": False,
                "updatedBy": None,
                "updatedAt": None,
            }
        return self._quota_view(row)

    @staticmethod
    def _value(session: Session, tenant_id: uuid.UUID, period: str, metric: str) -> int:
        row = session.get(UsageCounter, (tenant_id, period, metric))
        return int(row.value) if row is not None else 0

    def report(self, tenant_id: uuid.UUID, principal: Principal) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        self._tenant(tenant_id)
        period = current_period()
        quota = self.get_quota(tenant_id)
        limits = quota.limits_json if quota else {}
        metrics: list[dict[str, Any]] = []
        for metric in METRICS:
            used = self._value(self.session, tenant_id, period, metric)
            limit = limits.get(metric) if isinstance(limits, dict) else None
            metrics.append(
                {
                    "metric": metric,
                    "used": used,
                    "limit": limit,
                    "percent": round(used / limit * 100, 2) if isinstance(limit, int) and limit else None,
                }
            )
        return {"tenantId": str(tenant_id), "period": period, "metrics": metrics}

    def meter(
        self,
        tenant_id: uuid.UUID,
        metric: str,
        amount: int = 1,
        *,
        now: datetime | None = None,
    ) -> bool:
        """Record usage when a quota is configured; raise when it would exceed."""

        if metric not in METRICS or amount < 1:
            raise UsageError(f"invalid usage metric or amount: {metric}/{amount}")
        quota = self.get_quota(tenant_id)
        if quota is None or not isinstance(quota.limits_json, dict) or metric not in quota.limits_json:
            return False
        limit = quota.limits_json[metric]
        period = current_period(now)
        used = self._value(self.session, tenant_id, period, metric)
        if quota.enforcement and used + amount > limit:
            raise UsageQuotaExceeded(metric, int(limit), period)
        self.session.execute(
            insert(UsageCounter)
            .values(tenant_id=tenant_id, period=period, metric=metric, value=amount)
            .on_conflict_do_update(
                index_elements=["tenant_id", "period", "metric"],
                set_={"value": UsageCounter.value + amount},
            )
        )
        return True
