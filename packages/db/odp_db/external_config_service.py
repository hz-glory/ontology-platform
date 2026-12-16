"""FDE config-as-code assets outside the ontology pack (D10).

External app and pipeline configs are registered per project and snapshotted
into ontology branches. The branch review then shows added/removed/conflict
for these assets alongside the pack-defined resources, with an explicit
review audit trail. Only structured JSON config is accepted - no code execution.
"""

from __future__ import annotations

import copy
import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import BUILDER_ROLES, MEMBER_ROLES
from odp_core.ids import uuid7
from odp_core.ontology.global_branching import plan_external_resources
from odp_db.models import AuditEvent, ExternalConfig, OntologyBranch, Project

KINDS = ("app", "pipeline")
_SLUG = re.compile(r"^[a-z][a-z0-9-]{0,127}$")


class ExternalConfigError(ValueError):
    code = "EXTERNAL_CONFIG_ERROR"
    status_code = 400

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class ExternalConfigNotFound(ExternalConfigError):
    code = "EXTERNAL_CONFIG_NOT_FOUND"
    status_code = 404


class ExternalConfigService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ExternalConfigNotFound(f"project not found: {project_id}")
        return project

    @staticmethod
    def _validate(kind: str, slug: str, config: Any) -> dict[str, Any]:
        if kind not in KINDS:
            raise ExternalConfigError("kind must be app or pipeline", [{"field": "kind"}])
        if not _SLUG.fullmatch(slug):
            raise ExternalConfigError("slug must be a lowercase kebab-case name", [{"field": "slug"}])
        if not isinstance(config, dict) or not config:
            raise ExternalConfigError("config must be a non-empty object", [{"field": "config"}])
        return copy.deepcopy(config)

    def list_configs(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        kind: str | None = None,
    ) -> tuple[dict[str, Any], ...]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        statement = select(ExternalConfig).where(ExternalConfig.project_id == project.id)
        if kind is not None:
            statement = statement.where(ExternalConfig.kind == kind)
        rows = self.session.scalars(statement.order_by(ExternalConfig.kind, ExternalConfig.slug)).all()
        return tuple(
            {
                "id": str(row.id),
                "kind": row.kind,
                "slug": row.slug,
                "config": copy.deepcopy(row.config_json),
                "revision": row.revision,
                "updatedBy": row.updated_by,
                "updatedAt": row.updated_at.isoformat(),
            }
            for row in rows
        )

    def upsert_config(
        self,
        project_id: uuid.UUID,
        kind: str,
        slug: str,
        config: Any,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        project = self._project(project_id, principal)
        normalized = self._validate(kind, slug, config)
        row = self.session.scalar(
            select(ExternalConfig).where(
                ExternalConfig.project_id == project.id,
                ExternalConfig.kind == kind,
                ExternalConfig.slug == slug,
            )
        )
        if row is None:
            row = ExternalConfig(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                kind=kind,
                slug=slug,
                config_json=normalized,
                revision=1,
                updated_by=principal.subject,
            )
            self.session.add(row)
        else:
            row.config_json = normalized
            row.revision += 1
            row.updated_by = principal.subject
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
                event_type="external_config.upserted",
                resource_type="external_config",
                resource_id=f"{kind}/{slug}",
                after=normalized,
                event_metadata={"revision": row.revision},
            )
        )
        self.session.commit()
        return {
            "id": str(row.id),
            "kind": row.kind,
            "slug": row.slug,
            "config": copy.deepcopy(row.config_json),
            "revision": row.revision,
            "updatedBy": row.updated_by,
            "updatedAt": row.updated_at.isoformat(),
        }

    def snapshot(self, project_id: uuid.UUID, principal: Principal) -> dict[str, Any]:
        """Branch-snapshot shape: {app: {slug: config}, pipeline: {slug: config}}."""

        result: dict[str, Any] = {kind: {} for kind in KINDS}
        for item in self.list_configs(project_id, principal):
            result[item["kind"]][item["slug"]] = copy.deepcopy(item["config"])
        return result

    @staticmethod
    def plan_branch(branch: OntologyBranch, current: dict[str, Any]) -> dict[str, Any]:
        return plan_external_resources(
            branch.base_external_configs_json or {},
            current,
            branch.external_configs_json or {},
        )

    def branch_plan(
        self, project_id: uuid.UUID, branch_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        branch = self.session.scalar(
            select(OntologyBranch).where(
                OntologyBranch.id == branch_id,
                OntologyBranch.project_id == project.id,
            )
        )
        if branch is None:
            raise ExternalConfigNotFound(f"branch not found: {branch_id}")
        return {
            **self.plan_branch(branch, self.snapshot(project.id, principal)),
            "branchId": str(branch.id),
            "branchSlug": branch.slug,
        }

    def review_branch(
        self, project_id: uuid.UUID, branch_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        """Record that an FDE reviewed the external-config part of a branch."""

        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        branch = self.session.scalar(
            select(OntologyBranch).where(
                OntologyBranch.id == branch_id,
                OntologyBranch.project_id == project.id,
            )
        )
        if branch is None:
            raise ExternalConfigNotFound(f"branch not found: {branch_id}")
        plan = self.plan_branch(branch, self.snapshot(project.id, principal))
        summary = {
            collection: len(entries) for collection, entries in plan["collections"].items()
        }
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
                event_type="ontology_branch.external_reviewed",
                resource_type="ontology_branch",
                resource_id=str(branch.id),
                event_metadata={
                    "branchSlug": branch.slug,
                    "externalChanges": summary,
                    "conflicts": plan["conflicts"],
                },
            )
        )
        self.session.commit()
        return {**plan, "branchId": str(branch.id), "reviewedBy": principal.subject}
