"""Development-only tenant/project lookup for the no-login Web shell."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_db.models import Project, Tenant


@dataclass(frozen=True, slots=True)
class DevContext:
    tenant_id: uuid.UUID
    tenant_slug: str
    tenant_name: str
    tenant_timezone: str
    tenant_locale: str
    project_id: uuid.UUID
    project_slug: str
    project_name: str


def resolve_dev_context(
    session: Session,
    *,
    tenant_slug: str,
    project_slug: str,
) -> DevContext | None:
    """Resolve a tenant/project pair by slug for local development."""

    tenant = session.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
    if tenant is None:
        return None
    project = session.scalar(
        select(Project).where(
            Project.tenant_id == tenant.id,
            Project.slug == project_slug,
        )
    )
    if project is None:
        return None
    return DevContext(
        tenant_id=tenant.id,
        tenant_slug=tenant.slug,
        tenant_name=tenant.name,
        tenant_timezone=tenant.timezone,
        tenant_locale=tenant.locale,
        project_id=project.id,
        project_slug=project.slug,
        project_name=project.name,
    )
