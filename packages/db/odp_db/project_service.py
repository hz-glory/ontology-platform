"""Project administration (D9/E4-T7).

Projects are the isolation unit for schema, data, actions, and audit. This
service implements the project CRUD surface on top of the same principal
boundary as the tenant service: reads require an active membership, writes
require builder+, archiving requires owner/admin. Non-member access is a
uniform 404 that does not leak existence.

Archived projects stay readable; the write-path guards live in the
individual services (``_active_project`` in ontology/object/action/import/
integration/object-set/kpi/agent/embedding), which raise ``PROJECT_ARCHIVED``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from odp_core.auth import AuthenticationError, AuthorizationError, Principal, require_role
from odp_core.enums import (
    BUILDER_ROLES,
    MANAGER_ROLES,
    MEMBER_ROLES,
    MembershipStatus,
    ProjectStatus,
    Role,
)
from odp_core.settings import Settings, get_settings
from odp_db.auth_service import AuthServiceError
from odp_db.models import AuditEvent, Membership, Project, Tenant
from odp_db.tenant_service import TenantService


class ProjectNotFound(AuthServiceError):
    code = "PROJECT_NOT_FOUND"
    status_code = 404

    def __init__(self, message: str = "project not found") -> None:
        super().__init__(message)


class ProjectSlugTaken(AuthServiceError):
    code = "PROJECT_SLUG_TAKEN"
    status_code = 409

    def __init__(self, slug: str) -> None:
        super().__init__(
            "project slug already exists in this tenant",
            details=[{"slug": slug}],
        )


class ProjectLimitReached(AuthServiceError):
    code = "PROJECT_LIMIT_REACHED"
    status_code = 409

    def __init__(self, limit: int) -> None:
        super().__init__(
            "tenant has reached the maximum number of projects",
            details=[{"maxProjectsPerTenant": limit}],
        )


@dataclass(frozen=True)
class ProjectView:
    id: uuid.UUID
    tenant_id: uuid.UUID
    tenant_slug: str
    tenant_name: str
    tenant_timezone: str
    tenant_locale: str
    slug: str
    name: str
    description: str | None
    status: str
    template_source: str | None
    created_at: datetime
    role: str


class ProjectService:
    """Session-scoped project administration."""

    def __init__(self, session: Any, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self._tenants = TenantService(session, settings=self.settings)

    # -- reads ---------------------------------------------------------------------

    def list_projects(self, principal: Principal) -> list[ProjectView]:
        """Projects across the tenants where the caller holds a membership."""

        if principal.is_development:
            require_role(principal, MANAGER_ROLES)
            rows = self.session.execute(
                select(Project, Tenant)
                .join(Tenant, Tenant.id == Project.tenant_id)
                .order_by(Tenant.created_at, Project.created_at)
            ).all()
            return [self._view(project, tenant, Role.OWNER.value) for project, tenant in rows]
        if principal.actor_id is None:
            raise AuthenticationError("principal has no user identity", code="USER_REQUIRED")
        rows = self.session.execute(
            select(Project, Tenant, Membership.role)
            .join(Tenant, Tenant.id == Project.tenant_id)
            .join(
                Membership,
                (Membership.tenant_id == Project.tenant_id)
                & (Membership.user_id == principal.actor_id)
                & (Membership.status == MembershipStatus.ACTIVE.value),
            )
            .order_by(Tenant.created_at, Project.created_at)
        ).all()
        return [self._view(project, tenant, role) for project, tenant, role in rows]

    def get_project(self, principal: Principal, project_id: uuid.UUID) -> ProjectView:
        project, tenant, role = self._project_of(principal, project_id, roles=MEMBER_ROLES)
        return self._view(project, tenant, role)

    # -- writes --------------------------------------------------------------------

    def create_project(
        self,
        principal: Principal,
        *,
        tenant_id: uuid.UUID,
        slug: str,
        name: str,
        description: str | None = None,
        template: str | None = None,
    ) -> ProjectView:
        """Create an active project; optionally install a built-in template draft."""

        tenant, role = self._tenants._tenant_of(principal, tenant_id, roles=BUILDER_ROLES)
        limit = self.settings.max_projects_per_tenant
        count = self.session.scalar(
            select(func.count()).select_from(Project).where(Project.tenant_id == tenant.id)
        )
        if count is not None and count >= limit:
            raise ProjectLimitReached(limit)
        existing = self.session.scalar(
            select(Project.id).where(Project.tenant_id == tenant.id, Project.slug == slug)
        )
        if existing is not None:
            raise ProjectSlugTaken(slug)

        project = Project(
            tenant_id=tenant.id,
            slug=slug,
            name=name,
            description=description,
            status=ProjectStatus.ACTIVE.value,
            template_source=template,
        )
        self.session.add(project)
        self.session.flush()
        self._audit(
            principal,
            tenant_id=tenant.id,
            project_id=project.id,
            event_type="project.created",
            resource_id=str(project.id),
            after=self._audit_after(project),
            metadata={"template": template} if template else None,
        )

        if template is not None:
            from odp_db.ontology_service import OntologyService

            # Shares the session: the draft install commits together with the
            # project row and the audit event; any failure rolls both back.
            OntologyService(self.session).install_template(project.id, template, principal)
            self.session.refresh(project)

        return self._view(project, tenant, role)

    def update_project(
        self,
        principal: Principal,
        project_id: uuid.UUID,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> ProjectView:
        project, tenant, role = self._project_of(principal, project_id, roles=BUILDER_ROLES)
        before = self._audit_after(project)
        if name is not None:
            project.name = name
        if description is not None:
            project.description = description
        self._audit(
            principal,
            tenant_id=tenant.id,
            project_id=project.id,
            event_type="project.updated",
            resource_id=str(project.id),
            before=before,
            after=self._audit_after(project),
        )
        return self._view(project, tenant, role)

    def archive_project(self, principal: Principal, project_id: uuid.UUID) -> ProjectView:
        """Archive a project; idempotent. Archived projects stay readable."""

        project, tenant, role = self._project_of(principal, project_id, roles=MANAGER_ROLES)
        if project.status == ProjectStatus.ARCHIVED.value:
            return self._view(project, tenant, role)
        before = self._audit_after(project)
        project.status = ProjectStatus.ARCHIVED.value
        self._audit(
            principal,
            tenant_id=tenant.id,
            project_id=project.id,
            event_type="project.archived",
            resource_id=str(project.id),
            before=before,
            after=self._audit_after(project),
        )
        return self._view(project, tenant, role)

    # -- internals -----------------------------------------------------------------

    def _project_of(
        self,
        principal: Principal,
        project_id: uuid.UUID,
        *,
        roles: frozenset[Role],
    ) -> tuple[Project, Tenant, str]:
        """Load the project for a member; anything else is a uniform 404."""

        project = self.session.get(Project, project_id)
        tenant = self.session.get(Tenant, project.tenant_id) if project is not None else None
        my_role: str | None
        if principal.is_development:
            require_role(principal, roles)
            if project is None or tenant is None:
                raise ProjectNotFound()
            my_role = Role.OWNER.value
            return project, tenant, my_role
        if principal.actor_id is not None and project is not None:
            my_role = self.session.scalar(
                select(Membership.role).where(
                    Membership.tenant_id == project.tenant_id,
                    Membership.user_id == principal.actor_id,
                    Membership.status == MembershipStatus.ACTIVE.value,
                )
            )
        else:
            my_role = None
        if project is None or tenant is None or my_role is None:
            raise ProjectNotFound()
        if Role(my_role) not in roles:
            raise AuthorizationError(
                "principal does not have a role required for this operation",
                required_roles=tuple(roles),
            )
        return project, tenant, my_role

    @staticmethod
    def _view(project: Project, tenant: Tenant, role: str) -> ProjectView:
        return ProjectView(
            id=project.id,
            tenant_id=tenant.id,
            tenant_slug=tenant.slug,
            tenant_name=tenant.name,
            tenant_timezone=tenant.timezone,
            tenant_locale=tenant.locale,
            slug=project.slug,
            name=project.name,
            description=project.description,
            status=project.status,
            template_source=project.template_source,
            created_at=project.created_at,
            role=role,
        )

    @staticmethod
    def _audit_after(project: Project) -> dict[str, Any]:
        return {
            "slug": project.slug,
            "name": project.name,
            "description": project.description,
            "status": project.status,
        }

    def _audit(
        self,
        principal: Principal,
        *,
        tenant_id: uuid.UUID,
        project_id: uuid.UUID,
        event_type: str,
        resource_id: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=tenant_id,
                project_id=project_id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="project",
                resource_id=resource_id,
                before=before,
                after=after,
                event_metadata=metadata,
            )
        )
