"""Ontology draft, validation, diff, publish, rollback, export, and audit services."""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role, require_role_or_grant_scope
from odp_core.enums import (
    BUILDER_ROLES,
    MANAGER_ROLES,
    MEMBER_ROLES,
    GrantScope,
    OntologyVersionStatus,
    ProjectStatus,
)
from odp_core.ids import uuid7
from odp_core.ontology import (
    RESOURCE_COLLECTIONS,
    OntologyDiff,
    TemplateNotFoundError,
    TemplateResourceRef,
    ValidationResult,
    ValidationStage,
    diff_packs,
    find_template_conflicts,
    find_template_overlap,
    load_json_schema,
    load_template_pack,
    merge_template_pack,
    pack_schema_path,
    protected_changes,
    resolved_value_type_config,
    template_warnings,
    validate_pack_semantics,
    validate_schema,
    value_types_for,
)
from odp_db.models import (
    ActionTypeIndex,
    AuditEvent,
    InterfaceIndex,
    LinkTypeIndex,
    ObjectLink,
    ObjectRecord,
    ObjectTypeIndex,
    OntologyPublishProposal,
    OntologyVersion,
    Project,
)
from odp_db.publish_guard import InstanceInventory, validate_publish_compatibility
from odp_db.semantic_index_jobs import enqueue_semantic_reindex


class OntologyServiceError(Exception):
    """Base error raised by the ontology version service."""

    code = "ONTOLOGY_ERROR"
    status_code = 400

    def __init__(
        self,
        message: str,
        *,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class ProjectNotFound(OntologyServiceError):
    code = "PROJECT_NOT_FOUND"
    status_code = 404

    def __init__(self, project_id: uuid.UUID) -> None:
        super().__init__(
            "project not found",
            details=[{"projectId": str(project_id)}],
        )


class ProjectArchived(OntologyServiceError):
    code = "PROJECT_ARCHIVED"
    status_code = 409

    def __init__(self, project_id: uuid.UUID) -> None:
        super().__init__(
            "archived projects cannot change ontology",
            details=[{"projectId": str(project_id)}],
        )


class DraftNotFound(OntologyServiceError):
    code = "DRAFT_NOT_FOUND"
    status_code = 404

    def __init__(self, project_id: uuid.UUID) -> None:
        super().__init__(
            "project has no ontology draft",
            details=[{"projectId": str(project_id)}],
        )


class VersionNotFound(OntologyServiceError):
    code = "ONTOLOGY_VERSION_NOT_FOUND"
    status_code = 404

    def __init__(self, project_id: uuid.UUID, version: int) -> None:
        super().__init__(
            "ontology version not found",
            details=[{"projectId": str(project_id), "version": version}],
        )


class PublishProposalNotFound(OntologyServiceError):
    code = "PUBLISH_PROPOSAL_NOT_FOUND"
    status_code = 404

    def __init__(self, proposal_id: uuid.UUID) -> None:
        super().__init__(
            "publish proposal not found",
            details=[{"proposalId": str(proposal_id)}],
        )


class PublishProposalNotPending(OntologyServiceError):
    code = "PUBLISH_PROPOSAL_NOT_PENDING"
    status_code = 409

    def __init__(self, proposal_id: uuid.UUID, status: str) -> None:
        super().__init__(
            "publish proposal is not pending",
            details=[{"proposalId": str(proposal_id), "status": status}],
        )


class ProtectedProposalReviewRequired(OntologyServiceError):
    code = "PROTECTED_PROPOSAL_REVIEW_REQUIRED"
    status_code = 403

    def __init__(self, protections: list[dict[str, Any]]) -> None:
        super().__init__(
            "protected resource changes require a reviewed publish proposal",
            details=[
                {
                    "protection": item.get("apiName"),
                    "minApprovals": item.get("minApprovals") or 1,
                    "changes": item.get("changes") or [],
                }
                for item in protections
            ],
        )


class ProtectedProposalReviewForbidden(OntologyServiceError):
    code = "PROTECTED_PROPOSAL_REVIEW_FORBIDDEN"
    status_code = 403

    def __init__(self, api_name: str) -> None:
        super().__init__(f"not allowed to review protected resource: {api_name}")


class PublishProposalDraftChanged(OntologyServiceError):
    code = "PUBLISH_PROPOSAL_DRAFT_CHANGED"
    status_code = 409

    def __init__(self, proposal_id: uuid.UUID, expected: int, actual: int) -> None:
        super().__init__(
            "draft changed after the proposal was submitted",
            details=[
                {
                    "proposalId": str(proposal_id),
                    "expectedRevision": expected,
                    "actualRevision": actual,
                }
            ],
        )


class OntologyNotPublished(OntologyServiceError):
    code = "ONTOLOGY_NOT_PUBLISHED"
    status_code = 404

    def __init__(self, project_id: uuid.UUID) -> None:
        super().__init__(
            "project has no published ontology",
            details=[{"projectId": str(project_id)}],
        )


class ObjectTypeNotFound(OntologyServiceError):
    code = "OBJECT_TYPE_NOT_FOUND"
    status_code = 404

    def __init__(self, api_name: str) -> None:
        super().__init__(
            "object type not found",
            details=[{"apiName": api_name}],
        )


class ActionTypeNotFound(OntologyServiceError):
    code = "ACTION_TYPE_NOT_FOUND"
    status_code = 404

    def __init__(self, api_name: str) -> None:
        super().__init__(
            "action type not found",
            details=[{"apiName": api_name}],
        )


class RevisionConflict(OntologyServiceError):
    code = "VERSION_CONFLICT"
    status_code = 409

    def __init__(self, expected_revision: int | None, actual_revision: int) -> None:
        super().__init__(
            "draft revision conflict",
            details=[
                {
                    "expectedRevision": expected_revision,
                    "actualRevision": actual_revision,
                }
            ],
        )


class InvalidVersionState(OntologyServiceError):
    code = "INVALID_VERSION_STATE"
    status_code = 409

    def __init__(self, version: int, status: str) -> None:
        super().__init__(
            "version is not in a rollbackable state",
            details=[{"version": version, "status": status}],
        )


class InvalidPack(OntologyServiceError):
    code = "INVALID_PACK"
    status_code = 400

    def __init__(self, message: str = "ontology pack must be a JSON object") -> None:
        super().__init__(message)


class OntologyInvalid(OntologyServiceError):
    code = "ONTOLOGY_INVALID"
    status_code = 422

    def __init__(self, validation: ValidationResult) -> None:
        super().__init__(
            "ontology pack failed validation",
            details=[issue.to_dict() for issue in validation.errors],
        )
        self.validation = validation


class TemplateNotFound(OntologyServiceError):
    code = "TEMPLATE_NOT_FOUND"
    status_code = 404

    def __init__(self, template: str) -> None:
        super().__init__(
            "ontology template not found",
            details=[{"template": template}],
        )


class TemplateConflict(OntologyServiceError):
    code = "TEMPLATE_CONFLICT"
    status_code = 409

    def __init__(self, conflicts: tuple[TemplateResourceRef, ...]) -> None:
        super().__init__(
            "template contains resources that conflict with the project draft",
            details=[conflict.to_dict() for conflict in conflicts],
        )
        self.conflicts = conflicts


@dataclass(frozen=True, slots=True)
class PublishResult:
    """Result of a successful publish transaction."""

    published: OntologyVersion
    draft: OntologyVersion
    validation: ValidationResult
    diff: OntologyDiff


@dataclass(frozen=True, slots=True)
class PublishProposalView:
    id: uuid.UUID
    project_id: uuid.UUID
    draft_revision: int
    status: str
    submitted_by: str
    submitted_by_actor_type: str
    note: str | None
    decision_note: str | None
    decided_at: datetime | None
    published_version: int | None
    change_summary: dict[str, Any]
    created_at: datetime
    grant_id: uuid.UUID | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "projectId": str(self.project_id),
            "draftRevision": self.draft_revision,
            "status": self.status,
            "submittedBy": self.submitted_by,
            "submittedByActorType": self.submitted_by_actor_type,
            "note": self.note,
            "decisionNote": self.decision_note,
            "decidedAt": self.decided_at.isoformat() if self.decided_at else None,
            "publishedVersion": self.published_version,
            "changeSummary": copy.deepcopy(self.change_summary),
            "createdAt": self.created_at.isoformat(),
            "grantId": str(self.grant_id) if self.grant_id else None,
        }


@dataclass(frozen=True, slots=True)
class TemplateInstallResult:
    """Result of installing a built-in template into a project draft."""

    template: str
    draft: OntologyVersion
    validation: ValidationResult
    conflicts: tuple[TemplateResourceRef, ...] = ()
    skipped: tuple[TemplateResourceRef, ...] = ()
    replaced: bool = False
    changed: bool = True


def default_schema_path() -> Path:
    """Resolve the pack schema for the package and Docker layouts."""

    return pack_schema_path()


@lru_cache(maxsize=4)
def _load_schema(path: str) -> dict[str, Any]:
    return load_json_schema(path)


def derive_action_target(action: dict[str, Any]) -> str | None:
    """Return the action's target object type when exactly one objectRef exists."""

    parameters = action.get("parameters")
    if not isinstance(parameters, list):
        return None
    targets = [
        parameter
        for parameter in parameters
        if isinstance(parameter, dict)
        and isinstance(parameter.get("dataType"), dict)
        and parameter["dataType"].get("type") == "objectRef"
    ]
    if len(targets) != 1:
        return None
    parameter = targets[0]
    if parameter.get("multiple") is True:
        return None
    data_type = parameter.get("dataType")
    object_type = data_type.get("objectType") if isinstance(data_type, dict) else None
    return object_type if isinstance(object_type, str) else None


class OntologyService:
    """Project-scoped ontology draft and version operations.

    Each public write method owns its transaction and commits before returning.
    Callers should use a request-scoped session (see ``odp_db.session``) and
    should not mix unrelated pending writes into the same session.
    """

    def __init__(self, session: Session, *, schema_path: str | Path | None = None) -> None:
        self.session = session
        resolved_path = Path(schema_path) if schema_path is not None else default_schema_path()
        self._schema = _load_schema(str(resolved_path))

    # ------------------------------------------------------------------
    # Validation, diff, and reads
    # ------------------------------------------------------------------

    def validate_pack(self, pack: Any) -> ValidationResult:
        schema_result = validate_schema(
            self._schema,
            pack,
            stage=ValidationStage.PACK_SCHEMA,
        )
        return schema_result.merge(validate_pack_semantics(pack))

    def get_draft(self, project_id: uuid.UUID, principal: Principal) -> OntologyVersion:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        draft = self._draft(project_id)
        if draft is None:
            raise DraftNotFound(project_id)
        return draft

    def list_versions(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> list[OntologyVersion]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        return list(
            self.session.scalars(
                select(OntologyVersion)
                .where(OntologyVersion.project_id == project_id)
                .order_by(OntologyVersion.version.desc())
            )
        )

    def get_version(
        self,
        project_id: uuid.UUID,
        version: int,
        principal: Principal,
    ) -> OntologyVersion:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        row = self._version(project_id, version)
        if row is None:
            raise VersionNotFound(project_id, version)
        return row

    def get_published(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> OntologyVersion | None:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        return self._latest_published(project_id)

    def list_object_types(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> list[ObjectTypeIndex]:
        published = self._require_published(project_id, principal)
        return list(
            self.session.scalars(
                select(ObjectTypeIndex)
                .where(ObjectTypeIndex.version_id == published.id)
                .order_by(ObjectTypeIndex.api_name)
            )
        )

    def get_object_type(
        self,
        project_id: uuid.UUID,
        api_name: str,
        principal: Principal,
    ) -> ObjectTypeIndex:
        published = self._require_published(project_id, principal)
        row = self.session.scalar(
            select(ObjectTypeIndex).where(
                ObjectTypeIndex.version_id == published.id,
                ObjectTypeIndex.api_name == api_name,
            )
        )
        if row is None:
            raise ObjectTypeNotFound(api_name)
        return row

    def list_link_types(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> list[LinkTypeIndex]:
        published = self._require_published(project_id, principal)
        return list(
            self.session.scalars(
                select(LinkTypeIndex)
                .where(LinkTypeIndex.version_id == published.id)
                .order_by(LinkTypeIndex.api_name)
            )
        )

    def list_action_types(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> list[ActionTypeIndex]:
        published = self._require_published(project_id, principal)
        return list(
            self.session.scalars(
                select(ActionTypeIndex)
                .where(ActionTypeIndex.version_id == published.id)
                .order_by(ActionTypeIndex.api_name)
            )
        )

    def get_action_type(
        self,
        project_id: uuid.UUID,
        api_name: str,
        principal: Principal,
    ) -> ActionTypeIndex:
        published = self._require_published(project_id, principal)
        row = self.session.scalar(
            select(ActionTypeIndex).where(
                ActionTypeIndex.version_id == published.id,
                ActionTypeIndex.api_name == api_name,
            )
        )
        if row is None:
            raise ActionTypeNotFound(api_name)
        return row

    def validate_draft(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> ValidationResult:
        require_role(principal, BUILDER_ROLES)
        self._project(project_id, principal)
        draft = self._draft(project_id)
        if draft is None:
            raise DraftNotFound(project_id)
        validation = self.validate_pack(draft.schema_json)
        published = self._latest_published(project_id)
        if published is not None:
            validation = validation.merge(
                validate_publish_compatibility(
                    published.schema_json,
                    draft.schema_json,
                    self._instance_inventory(project_id),
                )
            )
        return validation

    def diff_draft(self, project_id: uuid.UUID, principal: Principal) -> OntologyDiff:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        draft = self._draft(project_id)
        if draft is None:
            raise DraftNotFound(project_id)
        published = self._latest_published(project_id)
        before = published.schema_json if published is not None else {}
        return diff_packs(before, draft.schema_json)

    def diff_versions(
        self,
        project_id: uuid.UUID,
        before_version: int,
        after_version: int,
        principal: Principal,
    ) -> OntologyDiff:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        before = self._version(project_id, before_version)
        if before is None:
            raise VersionNotFound(project_id, before_version)
        after = self._version(project_id, after_version)
        if after is None:
            raise VersionNotFound(project_id, after_version)
        return diff_packs(before.schema_json, after.schema_json)

    def export_pack(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        version: int | None = None,
        format: Literal["yaml", "json"] = "yaml",
    ) -> str:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        if version is not None:
            row = self._version(project_id, version)
            if row is None:
                raise VersionNotFound(project_id, version)
        else:
            row = self._draft(project_id) or self._latest_published(project_id)
            if row is None:
                raise DraftNotFound(project_id)
        if format == "json":
            return json.dumps(row.schema_json, indent=2, ensure_ascii=False) + "\n"
        return yaml.safe_dump(
            row.schema_json,
            sort_keys=False,
            allow_unicode=True,
        )

    # ------------------------------------------------------------------
    # Draft writes
    # ------------------------------------------------------------------

    def put_draft(
        self,
        project_id: uuid.UUID,
        pack: dict[str, Any],
        expected_revision: int,
        principal: Principal,
    ) -> OntologyVersion:
        require_role_or_grant_scope(
            principal, BUILDER_ROLES, GrantScope.ONTOLOGY_WRITE_DRAFT
        )
        if not isinstance(pack, dict):
            raise InvalidPack()
        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            draft = self._draft(project.id)
            if draft is None:
                raise DraftNotFound(project.id)
            self._check_revision(draft, expected_revision)
            before = self._version_summary(draft)
            draft.schema_json = copy.deepcopy(pack)
            draft.revision = self._next_revision(project.id)
            draft.change_summary = None
            self.session.flush()
            self._audit(
                project,
                principal,
                event_type="schema.draft_updated",
                resource_id=str(draft.id),
                before=before,
                after=self._version_summary(draft),
            )
            self.session.flush()
            return draft

    def discard_draft(
        self,
        project_id: uuid.UUID,
        expected_revision: int,
        principal: Principal,
    ) -> None:
        require_role(principal, BUILDER_ROLES)
        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            draft = self._draft(project.id)
            if draft is None:
                raise DraftNotFound(project.id)
            self._check_revision(draft, expected_revision)
            self._audit(
                project,
                principal,
                event_type="schema.draft_updated",
                resource_id=str(draft.id),
                before=self._version_summary(draft),
                after=None,
                metadata={"action": "discarded"},
            )
            self.session.delete(draft)
            self.session.flush()

    def import_pack(
        self,
        project_id: uuid.UUID,
        pack: dict[str, Any],
        expected_revision: int | None,
        principal: Principal,
    ) -> OntologyVersion:
        require_role(principal, BUILDER_ROLES)
        if not isinstance(pack, dict):
            raise InvalidPack()
        validation = self.validate_pack(pack)
        if not validation.ok:
            raise OntologyInvalid(validation)

        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            draft = self._draft(project.id)
            if draft is not None:
                self._check_revision(draft, expected_revision)
                before = self._version_summary(draft)
                draft.schema_json = copy.deepcopy(pack)
                draft.revision = self._next_revision(project.id)
                draft.change_summary = None
                event_type = "schema.draft_updated"
                after = self._version_summary(draft)
            else:
                draft = OntologyVersion(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    version=self._next_version(project.id),
                    revision=self._next_revision(project.id),
                    status=OntologyVersionStatus.DRAFT.value,
                    schema_json=copy.deepcopy(pack),
                )
                self.session.add(draft)
                self.session.flush()
                before = None
                after = self._version_summary(draft)
                event_type = "schema.draft_created"
            self._audit(
                project,
                principal,
                event_type=event_type,
                resource_id=str(draft.id),
                before=before,
                after=after,
                metadata={"validationWarnings": len(validation.warnings)},
            )
            self.session.flush()
            return draft

    def install_template(
        self,
        project_id: uuid.UUID,
        template_name: str,
        principal: Principal,
        *,
        expected_revision: int | None = None,
        on_conflict: Literal["error", "skip"] = "error",
        replace_existing: bool = False,
    ) -> TemplateInstallResult:
        """Install a built-in template as the project draft.

        With no existing draft the pack is copied verbatim. If a draft or
        published version exists, same-name resources are merged only when they
        do not conflict. ``on_conflict="skip"`` keeps the existing resources and
        skips template conflicts; ``replace_existing=True`` replaces the draft
        contents after the caller confirms the overwrite.
        """

        require_role(principal, BUILDER_ROLES)
        if on_conflict not in ("error", "skip"):
            raise ValueError("on_conflict must be 'error' or 'skip'")
        try:
            template_pack = load_template_pack(template_name)
        except TemplateNotFoundError as exc:
            raise TemplateNotFound(template_name) from exc

        template_validation = self.validate_pack(template_pack)
        if not template_validation.ok:
            raise OntologyInvalid(template_validation)

        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            draft = self._draft(project.id)
            published = self._latest_published(project.id)
            if draft is not None:
                self._check_revision(draft, expected_revision)
                existing_pack = draft.schema_json
            elif published is not None:
                existing_pack = published.schema_json
            else:
                existing_pack = None

            had_draft = draft is not None
            conflicts: tuple[TemplateResourceRef, ...] = ()
            skipped: tuple[TemplateResourceRef, ...] = ()
            replaced = False

            if replace_existing:
                final_pack = copy.deepcopy(template_pack)
                replaced = had_draft
            elif existing_pack is None:
                final_pack = copy.deepcopy(template_pack)
            else:
                conflicts = find_template_conflicts(existing_pack, template_pack)
                skipped = find_template_overlap(existing_pack, template_pack)
                if conflicts and on_conflict == "error":
                    raise TemplateConflict(conflicts)
                final_pack = merge_template_pack(existing_pack, template_pack)

            validation = self.validate_pack(final_pack)
            if not validation.ok:
                raise OntologyInvalid(validation)
            validation = validation.merge(template_warnings(final_pack))
            changed = draft is None or final_pack != draft.schema_json

            if changed:
                metadata = {
                    "action": "install_template",
                    "template": template_name,
                    "replaced": replaced,
                    "skipped": [item.to_dict() for item in skipped],
                    "validationWarnings": len(validation.warnings),
                }
                if draft is not None:
                    before = self._version_summary(draft)
                    draft.schema_json = copy.deepcopy(final_pack)
                    draft.revision = self._next_revision(project.id)
                    draft.change_summary = None
                    self.session.flush()
                    self._audit(
                        project,
                        principal,
                        event_type="schema.draft_updated",
                        resource_id=str(draft.id),
                        before=before,
                        after=self._version_summary(draft),
                        metadata=metadata,
                    )
                else:
                    draft = OntologyVersion(
                        tenant_id=project.tenant_id,
                        project_id=project.id,
                        version=self._next_version(project.id),
                        revision=self._next_revision(project.id),
                        status=OntologyVersionStatus.DRAFT.value,
                        schema_json=copy.deepcopy(final_pack),
                    )
                    self.session.add(draft)
                    self.session.flush()
                    self._audit(
                        project,
                        principal,
                        event_type="schema.draft_created",
                        resource_id=str(draft.id),
                        before=None,
                        after=self._version_summary(draft),
                        metadata=metadata,
                    )
                self.session.flush()

            assert draft is not None
            return TemplateInstallResult(
                template=template_name,
                draft=draft,
                validation=validation,
                conflicts=conflicts,
                skipped=skipped,
                replaced=replaced,
                changed=changed,
            )

    # ------------------------------------------------------------------
    # Publish and rollback
    # ------------------------------------------------------------------

    def publish(
        self,
        project_id: uuid.UUID,
        expected_revision: int,
        principal: Principal,
    ) -> PublishResult:
        require_role(principal, MANAGER_ROLES)
        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            draft = self._draft(project.id)
            if draft is None:
                raise DraftNotFound(project.id)
            self._check_revision(draft, expected_revision)

            validation = self.validate_pack(draft.schema_json)
            previous = self._latest_published(project.id)
            if previous is not None:
                validation = validation.merge(
                    validate_publish_compatibility(
                        previous.schema_json,
                        draft.schema_json,
                        self._instance_inventory(project.id),
                    )
                )
            if not validation.ok:
                raise OntologyInvalid(validation)

            diff = diff_packs(
                previous.schema_json if previous is not None else {},
                draft.schema_json,
            )
            change_summary = self._change_summary(
                previous_version=previous.version if previous is not None else None,
                version=draft.version,
                diff=diff,
            )

            draft.status = OntologyVersionStatus.PUBLISHED.value
            draft.published_at = datetime.now(UTC)
            draft.change_summary = change_summary
            self.session.flush()
            self._refresh_indexes(draft)
            for item in (draft.schema_json.get("spec") or {}).get("objectTypes") or []:
                if isinstance(item, dict) and isinstance(item.get("apiName"), str):
                    enqueue_semantic_reindex(self.session, project.id, str(item["apiName"]))
            self.session.flush()

            new_draft = OntologyVersion(
                tenant_id=project.tenant_id,
                project_id=project.id,
                version=self._next_version(project.id),
                revision=self._next_revision(project.id),
                status=OntologyVersionStatus.DRAFT.value,
                schema_json=copy.deepcopy(draft.schema_json),
            )
            self.session.add(new_draft)
            self.session.flush()

            self._audit(
                project,
                principal,
                event_type="schema.published",
                resource_id=str(draft.id),
                before=self._version_summary(previous) if previous is not None else None,
                after=self._version_summary(draft),
                metadata={
                    "fromVersion": previous.version if previous is not None else None,
                    "toVersion": draft.version,
                    "diffSummary": diff.summary,
                },
            )
            self.session.flush()
            return PublishResult(
                published=draft,
                draft=new_draft,
                validation=validation,
                diff=diff,
            )

    # ------------------------------------------------------------------
    # FDE publish proposals
    # ------------------------------------------------------------------

    def submit_publish_proposal(
        self,
        project_id: uuid.UUID,
        expected_revision: int,
        principal: Principal,
        *,
        note: str | None = None,
    ) -> PublishProposalView:
        require_role_or_grant_scope(
            principal, BUILDER_ROLES, GrantScope.ONTOLOGY_WRITE_DRAFT
        )
        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            draft = self._draft(project.id)
            if draft is None:
                raise DraftNotFound(project.id)
            self._check_revision(draft, expected_revision)

            validation = self.validate_pack(draft.schema_json)
            previous = self._latest_published(project.id)
            if previous is not None:
                validation = validation.merge(
                    validate_publish_compatibility(
                        previous.schema_json,
                        draft.schema_json,
                        self._instance_inventory(project.id),
                    )
                )
            if not validation.ok:
                raise OntologyInvalid(validation)
            diff = diff_packs(
                previous.schema_json if previous is not None else {},
                draft.schema_json,
            )
            cleaned_note = note.strip() if isinstance(note, str) and note.strip() else None
            record = OntologyPublishProposal(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                draft_revision=draft.revision,
                snapshot=copy.deepcopy(draft.schema_json),
                change_summary={
                    **self._change_summary(
                        previous_version=previous.version if previous is not None else None,
                        version=draft.version,
                        diff=diff,
                    ),
                    "protectedResources": protected_changes(
                        previous.schema_json if previous is not None else {},
                        draft.schema_json,
                    ),
                },
                status="pending",
                submitted_by=principal.subject,
                submitted_by_actor_type=principal.actor_type.value,
                grant_id=principal.grant_id,
                note=cleaned_note[:2048] if cleaned_note else None,
            )
            self.session.add(record)
            self.session.flush()
            self._audit(
                project,
                principal,
                event_type="ontology.proposal_submitted",
                resource_id=str(record.id),
                before=None,
                after={"status": "pending", "draftRevision": draft.revision},
                metadata={
                    "submittedBy": principal.subject,
                    "grantId": str(principal.grant_id) if principal.grant_id else None,
                    "diffSummary": diff.summary,
                },
            )
            return self._proposal_view(record)

    def list_publish_proposals(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> tuple[PublishProposalView, ...]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        rows = self.session.scalars(
            select(OntologyPublishProposal)
            .where(OntologyPublishProposal.project_id == project_id)
            .order_by(OntologyPublishProposal.created_at.desc(), OntologyPublishProposal.id.desc())
        ).all()
        return tuple(self._proposal_view(row) for row in rows)

    def get_publish_proposal(
        self,
        proposal_id: uuid.UUID,
        principal: Principal,
    ) -> PublishProposalView:
        require_role(principal, MEMBER_ROLES)
        record = self._proposal(proposal_id, principal)
        return self._proposal_view(record)

    @staticmethod
    def _allowed_protected_reviewer(
        protection: dict[str, Any], principal: Principal
    ) -> bool:
        roles = {str(item) for item in protection.get("requiredRoles") or []}
        groups = {str(item) for item in protection.get("requiredGroups") or []}
        return bool(
            (roles and any(role.value in roles for role in principal.roles))
            or (groups and principal.groups & groups)
        )

    def _proposal_protections(self, record: OntologyPublishProposal) -> list[dict[str, Any]]:
        previous = self._latest_published(record.project_id)
        return protected_changes(
            previous.schema_json if previous is not None else {}, record.snapshot
        )

    def approve_protected_proposal(
        self, proposal_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        """Record a protected-resource review for a pending publish proposal."""

        require_role(principal, MANAGER_ROLES)
        with self._write():
            record = self._proposal(proposal_id, principal)
            if record.status != "pending":
                raise PublishProposalNotPending(proposal_id, record.status)
            project = self._project(record.project_id, principal)
            protections = self._proposal_protections(record)
            for protection in protections:
                if not self._allowed_protected_reviewer(protection, principal):
                    raise ProtectedProposalReviewForbidden(str(protection.get("apiName")))
                self._audit(
                    project,
                    principal,
                    event_type="ontology.proposal_protected_review",
                    resource_id=str(record.id),
                    before=None,
                    after={"status": record.status},
                    metadata={
                        "proposalId": str(record.id),
                        "protection": protection.get("apiName"),
                        "reviewer": principal.subject,
                    },
                )
            self.session.flush()
            return {
                "proposalId": str(record.id),
                "reviewed": [str(item.get("apiName")) for item in protections],
                "reviewer": principal.subject,
            }

    def _require_protected_proposal_reviews(
        self, record: OntologyPublishProposal, principal: Principal
    ) -> None:
        protections = self._proposal_protections(record)
        for protection in protections:
            rows = self.session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.project_id == record.project_id,
                    AuditEvent.event_type == "ontology.proposal_protected_review",
                    AuditEvent.event_metadata["proposalId"].astext == str(record.id),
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
                raise ProtectedProposalReviewRequired([protection])

    def decide_publish_proposal(
        self,
        proposal_id: uuid.UUID,
        principal: Principal,
        *,
        approve: bool,
        note: str | None = None,
    ) -> PublishProposalView:
        require_role(principal, MANAGER_ROLES)
        now = datetime.now(UTC)
        cleaned_note = note.strip() if isinstance(note, str) and note.strip() else None
        with self._write():
            record = self._proposal(proposal_id, principal)
            if record.status != "pending":
                raise PublishProposalNotPending(proposal_id, record.status)
            project = self._project(record.project_id, principal)
            before = {"status": record.status}
            if approve:
                self._require_protected_proposal_reviews(record, principal)
                draft = self._draft(project.id)
                if draft is None:
                    raise DraftNotFound(project.id)
                if draft.revision != record.draft_revision:
                    raise PublishProposalDraftChanged(
                        proposal_id, record.draft_revision, draft.revision
                    )
                draft.schema_json = copy.deepcopy(record.snapshot)
                draft.revision = self._next_revision(project.id)
                draft.change_summary = copy.deepcopy(record.change_summary)
                self.session.flush()
                result = self.publish(project.id, draft.revision, principal)
                record.status = "approved"
                record.published_version = result.published.version
                record.decided_at = now
                record.decision_note = cleaned_note[:2048] if cleaned_note else None
                after = {"status": "approved", "publishedVersion": result.published.version}
                event_type = "ontology.proposal_approved"
            else:
                record.status = "rejected"
                record.decided_at = now
                record.decision_note = cleaned_note[:2048] if cleaned_note else None
                after = {"status": "rejected"}
                event_type = "ontology.proposal_rejected"
            self.session.flush()
            self._audit(
                project,
                principal,
                event_type=event_type,
                resource_id=str(record.id),
                before=before,
                after=after,
                metadata={
                    "submittedBy": record.submitted_by,
                    "grantId": str(record.grant_id) if record.grant_id else None,
                },
            )
            return self._proposal_view(record)

    def _proposal(
        self,
        proposal_id: uuid.UUID,
        principal: Principal,
    ) -> OntologyPublishProposal:
        record = self.session.scalar(
            select(OntologyPublishProposal).where(
                OntologyPublishProposal.id == proposal_id,
            )
        )
        if record is None:
            raise PublishProposalNotFound(proposal_id)
        self._project(record.project_id, principal)
        return record

    @staticmethod
    def _proposal_view(record: OntologyPublishProposal) -> PublishProposalView:
        return PublishProposalView(
            id=record.id,
            project_id=record.project_id,
            draft_revision=record.draft_revision,
            status=record.status,
            submitted_by=record.submitted_by,
            submitted_by_actor_type=record.submitted_by_actor_type,
            note=record.note,
            decision_note=record.decision_note,
            decided_at=record.decided_at,
            published_version=record.published_version,
            change_summary=copy.deepcopy(record.change_summary),
            created_at=record.created_at,
            grant_id=record.grant_id,
        )

    def rollback(
        self,
        project_id: uuid.UUID,
        version: int,
        expected_revision: int | None,
        principal: Principal,
    ) -> OntologyVersion:
        require_role(principal, MANAGER_ROLES)
        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            target = self._version(project.id, version)
            if target is None:
                raise VersionNotFound(project.id, version)
            if target.status == OntologyVersionStatus.DRAFT.value:
                raise InvalidVersionState(target.version, target.status)

            draft = self._draft(project.id)
            if draft is not None:
                self._check_revision(draft, expected_revision)
                before = self._version_summary(draft)
                draft.schema_json = copy.deepcopy(target.schema_json)
                draft.revision = self._next_revision(project.id)
                draft.change_summary = {
                    "rollbackFromVersion": target.version,
                }
                after = self._version_summary(draft)
            else:
                draft = OntologyVersion(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    version=self._next_version(project.id),
                    revision=self._next_revision(project.id),
                    status=OntologyVersionStatus.DRAFT.value,
                    schema_json=copy.deepcopy(target.schema_json),
                    change_summary={"rollbackFromVersion": target.version},
                )
                self.session.add(draft)
                self.session.flush()
                before = None
                after = self._version_summary(draft)

            self._audit(
                project,
                principal,
                event_type="schema.rollback_started",
                resource_id=str(draft.id),
                before=before,
                after=after,
                metadata={"rollbackFromVersion": target.version},
            )
            self.session.flush()
            return draft

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @contextmanager
    def _write(self) -> Iterator[None]:
        try:
            yield
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def _project(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        lock: bool = False,
    ) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        if lock:
            statement = statement.with_for_update()
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _active_project(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        lock: bool,
    ) -> Project:
        project = self._project(project_id, principal, lock=lock)
        if project.status != ProjectStatus.ACTIVE.value:
            raise ProjectArchived(project_id)
        return project

    def _require_published(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> OntologyVersion:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        published = self._latest_published(project_id)
        if published is None:
            raise OntologyNotPublished(project_id)
        return published

    def _draft(self, project_id: uuid.UUID) -> OntologyVersion | None:
        return self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == OntologyVersionStatus.DRAFT.value,
            )
        )

    def _version(self, project_id: uuid.UUID, version: int) -> OntologyVersion | None:
        return self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.version == version,
            )
        )

    def _latest_published(self, project_id: uuid.UUID) -> OntologyVersion | None:
        return self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )

    def _instance_inventory(self, project_id: uuid.UUID) -> InstanceInventory:
        """Count every instance, including archived objects, for publish guards."""

        object_rows = self.session.execute(
            select(ObjectRecord.object_type, func.count())
            .where(ObjectRecord.project_id == project_id)
            .group_by(ObjectRecord.object_type)
        )
        link_rows = self.session.execute(
            select(ObjectLink.link_type, func.count())
            .where(ObjectLink.project_id == project_id)
            .group_by(ObjectLink.link_type)
        )
        return InstanceInventory(
            objects={str(name): int(count) for name, count in object_rows},
            links={str(name): int(count) for name, count in link_rows},
        )

    def _next_version(self, project_id: uuid.UUID) -> int:
        current = self.session.scalar(
            select(func.max(OntologyVersion.version)).where(
                OntologyVersion.project_id == project_id
            )
        )
        return int(current or 0) + 1

    def _next_revision(self, project_id: uuid.UUID) -> int:
        current = self.session.scalar(
            select(func.max(OntologyVersion.revision)).where(
                OntologyVersion.project_id == project_id
            )
        )
        return int(current or 0) + 1

    def _check_revision(self, draft: OntologyVersion, expected_revision: int | None) -> None:
        if expected_revision is None or expected_revision != draft.revision:
            raise RevisionConflict(expected_revision, draft.revision)

    def _refresh_indexes(self, version: OntologyVersion) -> None:
        spec = version.schema_json.get("spec")
        if not isinstance(spec, dict):
            spec = {}

        self.session.execute(
            delete(ObjectTypeIndex).where(ObjectTypeIndex.version_id == version.id)
        )
        self.session.execute(delete(LinkTypeIndex).where(LinkTypeIndex.version_id == version.id))
        self.session.execute(
            delete(ActionTypeIndex).where(ActionTypeIndex.version_id == version.id)
        )
        self.session.execute(delete(InterfaceIndex).where(InterfaceIndex.version_id == version.id))

        object_types = [
            item
            for item in (spec.get("objectTypes") or [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        ]
        for item in spec.get("interfaces") or []:
            if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
                continue
            config = copy.deepcopy(item)
            config["implementers"] = sorted(
                str(obj["apiName"])
                for obj in object_types
                if item["apiName"] in (obj.get("interfaces") or [])
            )
            self.session.add(
                InterfaceIndex(
                    version_id=version.id,
                    api_name=item["apiName"],
                    config_json=config,
                )
            )

        value_types = value_types_for(version.schema_json)
        for item in object_types:
            config = copy.deepcopy(item)
            for prop in config.get("properties") or []:
                if not isinstance(prop, dict):
                    continue
                resolved = resolved_value_type_config(prop, value_types)
                if resolved is not None:
                    prop["_valueTypeConfig"] = resolved
            self.session.add(
                ObjectTypeIndex(
                    version_id=version.id,
                    api_name=item["apiName"],
                    primary_key=str(item.get("primaryKey", "")),
                    title_key=str(item.get("titleKey", "")),
                    config_json=config,
                )
            )

        for item in spec.get("linkTypes") or []:
            if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
                continue
            self.session.add(
                LinkTypeIndex(
                    version_id=version.id,
                    api_name=item["apiName"],
                    from_type=str(item.get("from", "")),
                    to_type=str(item.get("to", "")),
                    cardinality=str(item.get("cardinality", "")),
                    config_json=copy.deepcopy(item),
                )
            )

        for item in spec.get("actionTypes") or []:
            if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
                continue
            self.session.add(
                ActionTypeIndex(
                    version_id=version.id,
                    api_name=item["apiName"],
                    target_object_type=derive_action_target(item),
                    config_json=copy.deepcopy(item),
                )
            )

    def _audit(
        self,
        project: Project,
        principal: Principal,
        *,
        event_type: str,
        resource_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="ontology_version",
                resource_id=resource_id,
                before=before,
                after=after,
                event_metadata=metadata,
            )
        )

    @staticmethod
    def _pack_summary(pack: Any) -> dict[str, Any]:
        if not isinstance(pack, dict):
            return {"name": None, "packVersion": None, "counts": {}}
        metadata = pack.get("metadata")
        spec = pack.get("spec")
        metadata = metadata if isinstance(metadata, dict) else {}
        spec = spec if isinstance(spec, dict) else {}
        counts: dict[str, int] = {}
        for collection in RESOURCE_COLLECTIONS:
            items = spec.get(collection)
            counts[collection] = len(items) if isinstance(items, list) else 0
        return {
            "name": metadata.get("name"),
            "packVersion": metadata.get("version"),
            "counts": counts,
        }

    def _version_summary(self, version: OntologyVersion) -> dict[str, Any]:
        return {
            "id": str(version.id),
            "version": version.version,
            "revision": version.revision,
            "status": version.status,
            "pack": self._pack_summary(version.schema_json),
        }

    @staticmethod
    def _change_summary(
        *,
        previous_version: int | None,
        version: int,
        diff: OntologyDiff,
    ) -> dict[str, Any]:
        return {
            "fromVersion": previous_version,
            "toVersion": version,
            "summary": diff.summary,
            "changes": [
                {
                    "kind": resource.kind,
                    "apiName": resource.api_name,
                    "changeType": resource.change_type.value,
                }
                for resource in diff.resources
            ],
        }
