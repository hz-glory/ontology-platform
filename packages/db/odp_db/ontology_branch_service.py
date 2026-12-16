"""FDE ontology branches and three-way delta merge.

A branch snapshots a published ontology pack.  The FDE can edit the branch
draft independently while the main draft keeps evolving; a merge computes a
three-way diff and combines non-overlapping edits.  Overlapping field edits
are reported as conflicts rather than silently overwritten.
"""

from __future__ import annotations

import copy
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import BUILDER_ROLES, MANAGER_ROLES, MEMBER_ROLES
from odp_core.ids import uuid7
from odp_core.ontology.branching import MergePlan, MergeStrategy, plan_merge
from odp_core.ontology.global_branching import plan_external_resources, plan_global_resources
from odp_core.ontology.protected_resources import protected_changes
from odp_db.external_config_service import ExternalConfigService
from odp_db.models import AuditEvent, OntologyBranch, OntologyVersion, Project
from odp_db.ontology_service import (
    InvalidPack,
    OntologyInvalid,
    OntologyService,
    OntologyServiceError,
    ProjectNotFound,
    VersionNotFound,
)

BRANCH_ACTIVE = "active"
BRANCH_MERGED = "merged"
BRANCH_DISCARDED = "discarded"


class ProtectedReviewRequired(OntologyServiceError):
    code = "PROTECTED_REVIEW_REQUIRED"
    status_code = 403

    def __init__(self, protections: list[dict[str, Any]]) -> None:
        super().__init__(
            "protected resource changes require a reviewed branch merge",
            details=[
                {
                    "protection": item.get("apiName"),
                    "requiredRoles": item.get("requiredRoles") or [],
                    "requiredGroups": item.get("requiredGroups") or [],
                    "minApprovals": item.get("minApprovals") or 1,
                    "changes": item.get("changes") or [],
                }
                for item in protections
            ],
        )


class ProtectedReviewForbidden(OntologyServiceError):
    code = "PROTECTED_REVIEW_FORBIDDEN"
    status_code = 403

    def __init__(self, api_name: str) -> None:
        super().__init__(f"not allowed to review protected resource: {api_name}")


class BranchNotFound(OntologyServiceError):
    code = "BRANCH_NOT_FOUND"
    status_code = 404

    def __init__(self, branch_id: uuid.UUID) -> None:
        super().__init__(
            "ontology branch not found",
            details=[{"branchId": str(branch_id)}],
        )


class BranchAlreadyExists(OntologyServiceError):
    code = "BRANCH_ALREADY_EXISTS"
    status_code = 409

    def __init__(self, slug: str) -> None:
        super().__init__(
            "ontology branch slug already exists",
            details=[{"slug": slug}],
        )


class BranchNotActive(OntologyServiceError):
    code = "BRANCH_NOT_ACTIVE"
    status_code = 409

    def __init__(self, branch_id: uuid.UUID, status: str) -> None:
        super().__init__(
            "ontology branch is not active",
            details=[{"branchId": str(branch_id), "status": status}],
        )


class BranchRevisionConflict(OntologyServiceError):
    code = "BRANCH_REVISION_CONFLICT"
    status_code = 409

    def __init__(self, expected: int, actual: int) -> None:
        super().__init__(
            "branch revision conflict",
            details=[{"expectedRevision": expected, "actualRevision": actual}],
        )


class MergeConflictError(OntologyServiceError):
    code = "ONTOLOGY_MERGE_CONFLICT"
    status_code = 409

    def __init__(self, conflicts: list[dict[str, Any]]) -> None:
        super().__init__(
            "ontology branch has conflicting edits; resolve before merging",
            details=conflicts,
        )


class OntologyBranchService:
    """Create, edit, validate, and merge ontology branches."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._ontology = OntologyService(session)

    @contextmanager
    def _write(self) -> Iterator[None]:
        try:
            yield
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _branch(
        self,
        project_id: uuid.UUID,
        branch_id: uuid.UUID,
        principal: Principal,
        *,
        active: bool = False,
    ) -> OntologyBranch:
        self._project(project_id, principal)
        row = self.session.scalar(
            select(OntologyBranch).where(
                OntologyBranch.id == branch_id,
                OntologyBranch.project_id == project_id,
            )
        )
        if row is None:
            raise BranchNotFound(branch_id)
        if active and row.status != BRANCH_ACTIVE:
            raise BranchNotActive(branch_id, row.status)
        return row

    @staticmethod
    def _slugify(name: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
        return slug[:100] or "branch"

    @staticmethod
    def _view(row: OntologyBranch) -> dict[str, Any]:
        spec = row.schema_json.get("spec") if isinstance(row.schema_json, dict) else None
        counts: dict[str, int] = {}
        if isinstance(spec, dict):
            for collection, items in spec.items():
                counts[collection] = len(items) if isinstance(items, list) else 0
        return {
            "id": str(row.id),
            "name": row.name,
            "slug": row.slug,
            "baseVersion": row.base_version,
            "revision": row.revision,
            "status": row.status,
            "mergedVersion": row.merged_version,
            "createdBy": row.created_by,
            "updatedBy": row.updated_by,
            "createdAt": row.created_at.isoformat(),
            "updatedAt": row.updated_at.isoformat(),
            "counts": counts,
        }

    def _audit(
        self,
        project: Project,
        principal: Principal,
        *,
        event_type: str,
        branch: OntologyBranch,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="ontology_branch",
                resource_id=str(branch.id),
                before=None,
                after={
                    "id": str(branch.id),
                    "slug": branch.slug,
                    "baseVersion": branch.base_version,
                    "revision": branch.revision,
                    "status": branch.status,
                },
                event_metadata=metadata,
            )
        )

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def list_branches(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        rows = self.session.scalars(
            select(OntologyBranch)
            .where(OntologyBranch.project_id == project_id)
            .order_by(OntologyBranch.created_at.desc())
        ).all()
        return [self._view(row) for row in rows]

    def get_branch(
        self, project_id: uuid.UUID, branch_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        return self._view(self._branch(project_id, branch_id, principal))

    def get_draft(
        self, project_id: uuid.UUID, branch_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        row = self._branch(project_id, branch_id, principal)
        return {
            "id": str(row.id),
            "slug": row.slug,
            "revision": row.revision,
            "schema": copy.deepcopy(row.schema_json),
        }

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def create_branch(
        self,
        project_id: uuid.UUID,
        name: str,
        principal: Principal,
        *,
        from_version: int | None = None,
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        if not isinstance(name, str) or not name.strip():
            raise InvalidPack("branch name must not be empty")
        slug = self._slugify(name)
        with self._write():
            project = self._project(project_id, principal)
            if from_version is None:
                published = self._ontology.get_published(project.id, principal)
                if published is None:
                    raise VersionNotFound(project.id, 0)
                from_version = published.version
            base = self._ontology.get_version(project.id, from_version, principal)
            if base.status != "published":
                raise VersionNotFound(project.id, from_version)

            existing = self.session.scalar(
                select(OntologyBranch).where(
                    OntologyBranch.project_id == project.id,
                    OntologyBranch.slug == slug,
                )
            )
            if existing is not None:
                raise BranchAlreadyExists(slug)

            branch = OntologyBranch(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                name=name.strip(),
                slug=slug,
                base_version=base.version,
                schema_json=copy.deepcopy(base.schema_json),
                revision=1,
                status=BRANCH_ACTIVE,
                created_by=principal.subject,
                updated_by=principal.subject,
            )
            external = ExternalConfigService(self.session).snapshot(project.id, principal)
            branch.base_external_configs_json = copy.deepcopy(external)
            branch.external_configs_json = copy.deepcopy(external)
            self.session.add(branch)
            self.session.flush()
            self._audit(
                project,
                principal,
                event_type="ontology_branch.created",
                branch=branch,
                metadata={"baseVersion": base.version},
            )
            self.session.flush()
            return self._view(branch)

    def put_draft(
        self,
        project_id: uuid.UUID,
        branch_id: uuid.UUID,
        pack: dict[str, Any],
        expected_revision: int,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        if not isinstance(pack, dict):
            raise InvalidPack()
        with self._write():
            project = self._project(project_id, principal)
            branch = self._branch(project.id, branch_id, principal, active=True)
            if branch.revision != expected_revision:
                raise BranchRevisionConflict(expected_revision, branch.revision)

            validation = self._ontology.validate_pack(pack)
            if not validation.ok:
                raise OntologyInvalid(validation)
            # Compatibility with instance data is re-checked when the merged
            # main draft is published, as for any other draft edit.
            branch.schema_json = copy.deepcopy(pack)
            branch.external_configs_json = copy.deepcopy(
                ExternalConfigService(self.session).snapshot(project.id, principal)
            )
            branch.revision += 1
            branch.updated_by = principal.subject
            self.session.flush()
            self._audit(
                project,
                principal,
                event_type="ontology_branch.updated",
                branch=branch,
            )
            self.session.flush()
            return self._view(branch)

    def plan_merge(
        self,
        project_id: uuid.UUID,
        branch_id: uuid.UUID,
        principal: Principal,
        *,
        strategy: MergeStrategy = "safe",
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        branch = self._branch(project_id, branch_id, principal)
        base = self._ontology.get_version(project_id, branch.base_version, principal)
        main_draft = self._ontology.get_draft(project_id, principal)
        plan = plan_merge(
            base.schema_json,
            main_draft.schema_json,
            branch.schema_json,
            strategy=strategy,
        )
        payload = plan.to_dict()
        payload.update(
            {
                "branchId": str(branch.id),
                "branchSlug": branch.slug,
                "branchRevision": branch.revision,
                "baseVersion": branch.base_version,
                "mainRevision": main_draft.revision,
                "mainVersion": main_draft.version,
                "protectedResources": protected_changes(
                    base.schema_json, plan.merged_pack
                ),
                "globalResources": plan_global_resources(
                    base.schema_json, main_draft.schema_json, branch.schema_json
                ),
                "externalResources": plan_external_resources(
                    branch.base_external_configs_json or {},
                    ExternalConfigService(self.session).snapshot(project_id, principal),
                    branch.external_configs_json or {},
                ),
            }
        )
        return payload

    def global_plan(
        self, project_id: uuid.UUID, branch_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        """Cross-resource branch review: every ontology-defined asset, all at once."""

        require_role(principal, MEMBER_ROLES)
        branch = self._branch(project_id, branch_id, principal)
        base = self._ontology.get_version(project_id, branch.base_version, principal)
        main_draft = self._ontology.get_draft(project_id, principal)
        return {
            "branchId": str(branch.id),
            "branchRevision": branch.revision,
            **plan_global_resources(
                base.schema_json, main_draft.schema_json, branch.schema_json
            ),
            "externalResources": plan_external_resources(
                branch.base_external_configs_json or {},
                ExternalConfigService(self.session).snapshot(project_id, principal),
                branch.external_configs_json or {},
            ),
        }

    def _build_plan(
        self,
        project_id: uuid.UUID,
        branch_id: uuid.UUID,
        principal: Principal,
        strategy: MergeStrategy,
    ) -> tuple[OntologyBranch, OntologyVersion, MergePlan]:
        branch = self._branch(project_id, branch_id, principal, active=True)
        base = self._ontology.get_version(project_id, branch.base_version, principal)
        main_draft = self._ontology.get_draft(project_id, principal)
        plan = plan_merge(
            base.schema_json,
            main_draft.schema_json,
            branch.schema_json,
            strategy=strategy,
        )
        return branch, main_draft, plan

    @staticmethod
    def _allowed_reviewer(protection: dict[str, Any], principal: Principal) -> bool:
        roles = {str(item) for item in protection.get("requiredRoles") or []}
        groups = {str(item) for item in protection.get("requiredGroups") or []}
        return bool(
            (roles and any(role.value in roles for role in principal.roles))
            or (groups and principal.groups & groups)
        )

    def approve_protected_merge(
        self, project_id: uuid.UUID, branch_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        """Record a protected-resource review for the branch's current revision."""

        require_role(principal, MANAGER_ROLES)
        with self._write():
            project = self._project(project_id, principal)
            branch = self._branch(project.id, branch_id, principal, active=True)
            base = self._ontology.get_version(project.id, branch.base_version, principal)
            protections = protected_changes(base.schema_json, branch.schema_json)
            for protection in protections:
                if not self._allowed_reviewer(protection, principal):
                    raise ProtectedReviewForbidden(str(protection.get("apiName")))
                self._audit(
                    project,
                    principal,
                    event_type="ontology_branch.protected_review",
                    branch=branch,
                    metadata={
                        "branchId": str(branch.id),
                        "branchRevision": branch.revision,
                        "protection": protection.get("apiName"),
                        "reviewer": principal.subject,
                    },
                )
            self.session.flush()
            return {
                "branchId": str(branch.id),
                "branchRevision": branch.revision,
                "reviewed": [str(item.get("apiName")) for item in protections],
                "reviewer": principal.subject,
            }

    def _require_protected_reviews(
        self,
        project: Project,
        branch: OntologyBranch,
        protections: list[dict[str, Any]],
    ) -> None:
        for protection in protections:
            rows = self.session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.project_id == project.id,
                    AuditEvent.event_type == "ontology_branch.protected_review",
                    AuditEvent.event_metadata["branchId"].astext == str(branch.id),
                    AuditEvent.event_metadata["branchRevision"].astext
                    == str(branch.revision),
                    AuditEvent.event_metadata["protection"].astext
                    == str(protection.get("apiName")),
                )
                .order_by(AuditEvent.created_at)
            ).all()
            reviewers = {
                str(
                    row.actor_id
                    or (row.event_metadata or {}).get("reviewer")
                    or row.id
                )
                for row in rows
            }
            if len(reviewers) < int(protection.get("minApprovals") or 1):
                raise ProtectedReviewRequired([protection])

    def merge(
        self,
        project_id: uuid.UUID,
        branch_id: uuid.UUID,
        expected_main_revision: int,
        principal: Principal,
        *,
        strategy: MergeStrategy = "safe",
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        if strategy not in {"safe", "branch-wins", "main-wins"}:
            raise InvalidPack(f"invalid merge strategy: {strategy!r}")

        branch, main_draft, plan = self._build_plan(
            project_id, branch_id, principal, strategy
        )
        base = self._ontology.get_version(project_id, branch.base_version, principal)
        project = self._project(project_id, principal)
        if not plan.can_merge:
            raise MergeConflictError([conflict.to_dict() for conflict in plan.conflicts])
        if main_draft.revision != expected_main_revision:
            raise BranchRevisionConflict(expected_main_revision, main_draft.revision)

        validation = self._ontology.validate_pack(plan.merged_pack)
        if not validation.ok:
            raise OntologyInvalid(validation)
        protections = protected_changes(base.schema_json, plan.merged_pack)
        if protections:
            self._require_protected_reviews(project, branch, protections)

        # OntologyService.put_draft owns its transaction and audit trail.
        updated_draft = self._ontology.put_draft(
            project_id,
            plan.merged_pack,
            expected_main_revision,
            principal,
        )

        with self._write():
            project = self._project(project_id, principal)
            current = self._branch(project.id, branch_id, principal, active=True)
            current.status = BRANCH_MERGED
            current.merged_version = updated_draft.version
            current.updated_by = principal.subject
            self.session.flush()
            self._audit(
                project,
                principal,
                event_type="ontology_branch.merged",
                branch=current,
                metadata={
                    "strategy": strategy,
                    "baseVersion": branch.base_version,
                    "mainVersion": updated_draft.version,
                    "branchRevision": branch.revision,
                },
            )
            self.session.flush()
            return {
                "branch": self._view(current),
                "mainVersion": updated_draft.version,
                "mainRevision": updated_draft.revision,
                "strategy": strategy,
                "diff": plan.branch_diff.to_dict(),
            }

    def discard_branch(
        self,
        project_id: uuid.UUID,
        branch_id: uuid.UUID,
        principal: Principal,
    ) -> None:
        require_role(principal, BUILDER_ROLES)
        with self._write():
            project = self._project(project_id, principal)
            branch = self._branch(project.id, branch_id, principal, active=True)
            branch.status = BRANCH_DISCARDED
            branch.updated_by = principal.subject
            self.session.flush()
            self._audit(
                project,
                principal,
                event_type="ontology_branch.discarded",
                branch=branch,
            )
            self.session.flush()
