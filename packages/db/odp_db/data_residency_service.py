"""Tenant data residency configuration and export guardrails (stage C).

This is configuration-level residency governance for private deployments: a
tenant declares its data region, the operator pins the deployment region via
``ODP_DATA_REGION``, and exports are blocked when the two disagree unless an
explicit, audited override is set. It does not move data between regions.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES
from odp_core.ids import uuid7
from odp_core.settings import get_settings
from odp_db.models import AuditEvent, Tenant

_REGION = re.compile(r"^[a-z][a-z0-9-]{0,62}$")


class DataResidencyViolation(Exception):
    code = "DATA_RESIDENCY_VIOLATION"
    status_code = 409

    def __init__(self, tenant_region: str, deployment_region: str) -> None:
        super().__init__(
            f"tenant data region {tenant_region!r} differs from deployment region "
            f"{deployment_region!r}; set an explicit residency override to export"
        )
        self.details = [
            {"tenantRegion": tenant_region},
            {"deploymentRegion": deployment_region},
        ]


class DataResidencyError(ValueError):
    code = "DATA_RESIDENCY_INVALID"
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class DataResidencyService:
    def __init__(self, session) -> None:  # noqa: ANN001
        self.session = session

    def _tenant(self, tenant_id: uuid.UUID) -> Tenant:
        tenant = self.session.get(Tenant, tenant_id)
        if tenant is None:
            raise DataResidencyError(f"tenant not found: {tenant_id}")
        return tenant

    def report(self, tenant_id: uuid.UUID, principal: Principal) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        tenant = self._tenant(tenant_id)
        deployment = get_settings().data_region
        region = tenant.data_region or ""
        compliant = not region or not deployment or region == deployment or bool(tenant.residency_override)
        return {
            "tenantId": str(tenant.id),
            "tenantRegion": region or None,
            "deploymentRegion": deployment or None,
            "override": bool(tenant.residency_override),
            "compliant": compliant,
        }

    def configure(
        self,
        tenant_id: uuid.UUID,
        *,
        data_region: str | None,
        override: bool,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        tenant = self._tenant(tenant_id)
        normalized = (data_region or "").strip().lower() or None
        if normalized is not None and not _REGION.fullmatch(normalized):
            raise DataResidencyError("dataRegion must be a lowercase region slug")
        tenant.data_region = normalized
        tenant.residency_override = bool(override)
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
                event_type="tenant.data_residency_updated",
                resource_type="tenant",
                resource_id=str(tenant.id),
                after={"dataRegion": normalized, "override": bool(override)},
            )
        )
        self.session.commit()
        return self.report(tenant.id, principal)

    def assert_export_allowed(self, tenant_id: uuid.UUID) -> None:
        tenant = self._tenant(tenant_id)
        deployment = get_settings().data_region
        region = tenant.data_region or ""
        if region and deployment and region != deployment and not tenant.residency_override:
            raise DataResidencyViolation(region, deployment)
