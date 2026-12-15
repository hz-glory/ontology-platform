"""Per-resource version history, diff and standalone rollback (D7).

Views, functions and automations are FDE configuration assets that often need
to be rolled back without rolling back the whole ontology. This service reads
their history from published ontology versions and writes a single resource
back into the current draft, leaving every other resource untouched.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, MEMBER_ROLES, OntologyVersionStatus
from odp_core.ids import uuid7
from odp_core.ontology.diff import ResourceCollection, diff_packs
from odp_db.models import AuditEvent, OntologyVersion, Project

SUPPORTED_KINDS: tuple[str, ...] = ("objectViews", "functions", "automations")
_KIND_TO_COLLECTION = {
    "objectViews": ResourceCollection.OBJECT_VIEWS,
    "functions": ResourceCollection.FUNCTIONS,
    "automations": ResourceCollection.AUTOMATIONS,
}


class ResourceVersionError(ValueError):
    code = "RESOURCE_VERSION_ERROR"
    status_code = 400

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class ResourceVersionNotFound(ResourceVersionError):
    code = "RESOURCE_VERSION_NOT_FOUND"
    status_code = 404


class ResourceRevisionConflict(ResourceVersionError):
    code = "RESOURCE_REVISION_CONFLICT"
    status_code = 409


@dataclass(frozen=True, slots=True)
class ResourceVersionEntry:
    version: int
    revision: int
    status: str
    published_at: datetime | None
    found: bool
    config: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "revision": self.revision,
            "status": self.status,
            "publishedAt": self.published_at.isoformat() if self.published_at else None,
            "found": self.found,
            "config": self.config,
        }


class ResourceVersionService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ResourceVersionNotFound(f"project not found: {project_id}")
        return project

    @staticmethod
    def _validate(kind: str) -> None:
        if kind not in SUPPORTED_KINDS:
            raise ResourceVersionError(
                f"unsupported resource kind: {kind}",
                [{"field": "kind", "expected": list(SUPPORTED_KINDS)}],
            )

    def _versions(self, project_id: uuid.UUID) -> Sequence[OntologyVersion]:
        return tuple(
            self.session.scalars(
                select(OntologyVersion)
                .where(OntologyVersion.project_id == project_id)
                .order_by(OntologyVersion.version.desc())
            ).all()
        )

    @staticmethod
    def _resource(version: OntologyVersion, kind: str, api_name: str) -> dict[str, Any] | None:
        spec = (version.schema_json or {}).get("spec") or {}
        items = spec.get(kind) or []
        for item in items:
            if isinstance(item, dict) and item.get("apiName") == api_name:
                return copy.deepcopy(item)
        return None

    def _version(self, project_id: uuid.UUID, version: int) -> OntologyVersion:
        row = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.version == version,
            )
        )
        if row is None:
            raise ResourceVersionNotFound(f"ontology version not found: {version}")
        return row

    def list_versions(
        self,
        project_id: uuid.UUID,
        kind: str,
        api_name: str,
        principal: Principal,
    ) -> tuple[ResourceVersionEntry, ...]:
        require_role(principal, MEMBER_ROLES)
        self._validate(kind)
        project = self._project(project_id, principal)
        rows: list[ResourceVersionEntry] = []
        for version in self._versions(project.id):
            config = self._resource(version, kind, api_name)
            rows.append(
                ResourceVersionEntry(
                    version=version.version,
                    revision=version.revision,
                    status=version.status,
                    published_at=version.published_at,
                    found=config is not None,
                    config=config,
                )
            )
        return tuple(rows)

    def diff_versions(
        self,
        project_id: uuid.UUID,
        kind: str,
        api_name: str,
        from_version: int,
        to_version: int,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        self._validate(kind)
        project = self._project(project_id, principal)
        before_version = self._version(project.id, from_version)
        after_version = self._version(project.id, to_version)
        before = self._resource(before_version, kind, api_name)
        after = self._resource(after_version, kind, api_name)
        if before is None and after is None:
            raise ResourceVersionNotFound(f"{kind}/{api_name} not found in either version")
        before_pack = {"spec": {kind: [before]}} if before else {"spec": {}}
        after_pack = {"spec": {kind: [after]}} if after else {"spec": {}}
        diff = diff_packs(before_pack, after_pack)
        resource = next(
            (item for item in diff.resources if item.api_name == api_name), None
        )
        return {
            "kind": kind,
            "apiName": api_name,
            "fromVersion": from_version,
            "toVersion": to_version,
            "changes": [change.to_dict() for change in resource.changes] if resource else [],
            "before": before,
            "after": after,
        }

    def rollback(
        self,
        project_id: uuid.UUID,
        kind: str,
        api_name: str,
        version: int,
        expected_revision: int,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        self._validate(kind)
        project = self._project(project_id, principal)
        target = self._version(project.id, version)
        if target.status == OntologyVersionStatus.DRAFT.value:
            raise ResourceVersionError("cannot roll back from a draft version")
        config = self._resource(target, kind, api_name)
        if config is None:
            raise ResourceVersionNotFound(f"{kind}/{api_name} not found in version {version}")

        draft = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == OntologyVersionStatus.DRAFT.value,
            )
        )
        if draft is None:
            published = self.session.scalar(
                select(OntologyVersion)
                .where(
                    OntologyVersion.project_id == project.id,
                    OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
                )
                .order_by(OntologyVersion.version.desc())
            )
            if published is None:
                raise ResourceVersionError("no published ontology to roll back into")
            draft = OntologyVersion(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                version=self._next_version(project.id),
                revision=1,
                status=OntologyVersionStatus.DRAFT.value,
                schema_json=copy.deepcopy(published.schema_json),
            )
            self.session.add(draft)
            self.session.flush()
        if draft.revision != expected_revision:
            raise ResourceRevisionConflict(
                f"draft revision is {draft.revision}, expected {expected_revision}",
                [{"field": "expectedRevision", "current": draft.revision}],
            )

        before = self._resource(draft, kind, api_name)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack.setdefault("spec", {})
        items = [item for item in (spec.get(kind) or []) if isinstance(item, dict)]
        items = [item for item in items if item.get("apiName") != api_name]
        items.append(copy.deepcopy(config))
        spec[kind] = items
        draft.schema_json = pack
        draft.revision = self._next_revision(project.id)
        summary = copy.deepcopy(draft.change_summary or {})
        summary["resourceRollback"] = {
            "kind": kind,
            "apiName": api_name,
            "fromVersion": version,
        }
        draft.change_summary = summary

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
                event_type="schema.resource_rollback_started",
                resource_type=kind,
                resource_id=api_name,
                before=before,
                after=copy.deepcopy(config),
                event_metadata={"fromVersion": version},
            )
        )
        self.session.commit()
        return {
            "kind": kind,
            "apiName": api_name,
            "rolledBackFromVersion": version,
            "draftVersion": draft.version,
            "revision": draft.revision,
            "resource": copy.deepcopy(config),
        }

    def _next_revision(self, project_id: uuid.UUID) -> int:
        current = self.session.scalar(
            select(func.max(OntologyVersion.revision)).where(
                OntologyVersion.project_id == project_id
            )
        )
        return int(current or 0) + 1

    def _next_version(self, project_id: uuid.UUID) -> int:
        current = self.session.scalar(
            select(func.max(OntologyVersion.version)).where(
                OntologyVersion.project_id == project_id
            )
        )
        return int(current or 0) + 1
