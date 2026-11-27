"""Multi-source duplicate detection and governed merge (R4-4b)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, MEMBER_ROLES, OntologyVersionStatus
from odp_db.models import AuditEvent, ObjectRecord, OntologyVersion, Project
from odp_db.object_service import ObjectNotFound, ObjectService
from odp_db.ontology_service import ProjectNotFound


class EntityResolutionNotFound(ValueError):
    code = "ENTITY_RESOLUTION_NOT_FOUND"
    status_code = 404

    def __init__(self, name: str) -> None:
        super().__init__(f"entity resolution not found: {name}")


class EntityResolutionService:
    """Detect duplicate objects by declared keys and merge them via archive."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_rules(self, project_id: uuid.UUID, principal: Principal) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        version = self._published(project_id, principal)
        spec = (version.schema_json.get("spec") if version is not None else {}) or {}
        return [
            dict(item)
            for item in spec.get("entityResolutions") or []
            if isinstance(item, dict)
        ]

    def find_duplicates(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        rule = self._rule(project_id, name, principal)
        project = self._project(project_id, principal)
        keys = [str(key) for key in rule.get("matchKeys") or []]
        source = rule.get("sourceProperty")
        records = self.session.execute(
            select(ObjectRecord)
            .where(
                ObjectRecord.project_id == project.id,
                ObjectRecord.object_type == rule.get("objectType"),
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.primary_key)
        ).scalars().all()

        groups: dict[tuple[str, ...], list[ObjectRecord]] = defaultdict(list)
        for record in records:
            signature = tuple(
                str(record.data.get(key)) if record.data.get(key) is not None else ""
                for key in keys
            )
            if any(signature):
                groups[signature].append(record)

        duplicates = []
        for signature, members in sorted(groups.items()):
            if len(members) < 2:
                continue
            duplicates.append(
                {
                    "signature": dict(zip(keys, signature, strict=True)),
                    "objects": [
                        {
                            "primaryKey": member.primary_key,
                            "title": member.title,
                            "revision": member.revision,
                            "source": member.data.get(source) if isinstance(source, str) else None,
                        }
                        for member in members
                    ],
                }
            )
        return {"apiName": name, "objectType": rule.get("objectType"), "duplicates": duplicates}

    def merge(
        self,
        project_id: uuid.UUID,
        name: str,
        survivor: str,
        duplicates: list[str],
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        rule = self._rule(project_id, name, principal)
        project = self._project(project_id, principal)
        object_type = str(rule.get("objectType"))
        objects = ObjectService(self.session)
        try:
            objects.get_object(project_id, object_type, survivor, principal)
        except ObjectNotFound:
            return {"merged": 0, "error": "survivor not found"}
        merged = 0
        for primary_key in duplicates:
            if primary_key == survivor:
                continue
            try:
                record = objects.get_object(project_id, object_type, primary_key, principal)
            except ObjectNotFound:
                continue
            try:
                objects.archive_object(
                    project_id,
                    object_type,
                    primary_key,
                    record.revision,
                    principal,
                    idempotency_key=f"merge:{name}:{survivor}:{primary_key}",
                )
            except Exception:
                self.session.rollback()
                continue
            self.session.add(
                AuditEvent(
                    id=uuid.uuid4(),
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    actor_type=principal.actor_type.value,
                    actor_id=principal.actor_id,
                    event_type="entity.resolved",
                    resource_type="entity_resolution",
                    resource_id=name,
                    event_metadata={
                        "survivor": survivor,
                        "merged": primary_key,
                        "objectType": object_type,
                    },
                )
            )
            self.session.commit()
            merged += 1
        return {"apiName": name, "survivor": survivor, "merged": merged}

    def _rule(self, project_id: uuid.UUID, name: str, principal: Principal) -> dict[str, Any]:
        for rule in self.list_rules(project_id, principal):
            if rule.get("apiName") == name:
                return rule
        raise EntityResolutionNotFound(name)

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _published(self, project_id: uuid.UUID, principal: Principal) -> OntologyVersion | None:
        project = self._project(project_id, principal)
        return self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
