"""Publish-time blast-radius analysis for ontology changes (R4-1)."""

from __future__ import annotations

import uuid
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, OntologyVersionStatus
from odp_db.models import ObjectMapping, OntologyVersion, Project
from odp_db.ontology_service import ProjectNotFound


class ImpactService:
    """Report which downstream resources a draft change would affect."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def analyze(self, project_id: uuid.UUID, principal: Principal) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        draft = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == "draft",
            )
        )
        published = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        if draft is None:
            return {"objectTypes": {}, "affected": {"actions": [], "views": [], "automations": [], "syncs": []}}
        before = published.schema_json if published is not None else {}
        after = draft.schema_json

        changed = self._changed_object_types(before, after)
        spec: dict[str, Any] = cast(dict[str, Any], after.get("spec") or {})
        affected: dict[str, list[dict[str, Any]]] = {
            "actions": [],
            "views": [],
            "automations": [],
            "syncs": [],
        }
        for object_type, properties in changed.items():
            for item in spec.get("actionTypes") or []:
                if not isinstance(item, dict):
                    continue
                params = item.get("parameters") or []
                targets = [
                    cast(dict[str, Any], param.get("dataType") or {}).get("objectType")
                    for param in params
                    if isinstance(param, dict) and isinstance(param.get("dataType"), dict)
                ]
                if object_type in targets:
                    affected["actions"].append(
                        {"apiName": item.get("apiName"), "objectType": object_type}
                    )
            for item in spec.get("objectViews") or []:
                if not isinstance(item, dict) or item.get("objectType") != object_type:
                    continue
                columns = [
                    str(column) for column in cast(list[Any], item.get("columns") or [])
                ]
                hit = [column for column in columns if column in properties]
                if hit:
                    affected["views"].append(
                        {"apiName": item.get("apiName"), "columns": hit}
                    )
            for item in spec.get("automations") or []:
                if not isinstance(item, dict) or item.get("objectType") != object_type:
                    continue
                condition: dict[str, Any] = cast(dict[str, Any], item.get("condition") or {})
                if condition.get("property") in properties:
                    affected["automations"].append(
                        {"apiName": item.get("apiName"), "property": condition.get("property")}
                    )
            syncs = self.session.scalars(
                select(ObjectMapping).where(
                    ObjectMapping.project_id == project.id,
                    ObjectMapping.object_type == object_type,
                )
            ).all()
            for sync in syncs:
                affected["syncs"].append(
                    {"id": str(sync.id), "objectType": object_type, "status": sync.status}
                )

        return {
            "objectTypes": changed,
            "affected": affected,
            "publishedVersion": published.version if published is not None else None,
            "draftRevision": draft.revision,
        }

    @staticmethod
    def _changed_object_types(
        before: dict[str, Any], after: dict[str, Any]
    ) -> dict[str, list[str]]:
        def types(pack: dict[str, Any]) -> dict[str, dict[str, Any]]:
            spec: dict[str, Any] = cast(dict[str, Any], pack.get("spec") or {})
            return {
                item["apiName"]: item
                for item in spec.get("objectTypes") or []
                if isinstance(item, dict) and isinstance(item.get("apiName"), str)
            }

        before_types = types(before)
        after_types = types(after)
        result: dict[str, list[str]] = {}
        for name in sorted(set(before_types) | set(after_types)):
            old = before_types.get(name)
            new = after_types.get(name)
            if old is None:
                result[name] = []
                continue
            if new is None:
                result[name] = []
                continue
            old_props = {
                str(item.get("apiName"))
                for item in old.get("properties") or []
                if isinstance(item, dict) and isinstance(item.get("apiName"), str)
            }
            new_props = {
                str(item.get("apiName"))
                for item in new.get("properties") or []
                if isinstance(item, dict) and isinstance(item.get("apiName"), str)
            }
            if old != new:
                result[name] = sorted(old_props ^ new_props)
        return result

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project
