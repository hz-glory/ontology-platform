"""FDE-defined automations: conditions that submit governed actions (R3-2)."""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, OntologyVersionStatus, ProjectStatus, Role
from odp_core.ids import uuid7
from odp_db.action_service import ActionService
from odp_db.models import AuditEvent, OntologyVersion, Project
from odp_db.object_service import ObjectFilter, ObjectService


class AutomationService:
    """Evaluate published automations and submit actions for matching objects."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_automations(self, project_id: uuid.UUID) -> list[dict[str, Any]]:
        version = self._published(project_id)
        if version is None:
            return []
        automations = version.schema_json.get("spec", {}).get("automations") or []
        return [copy.deepcopy(item) for item in automations if isinstance(item, dict)]

    def run_project(self, project: Project) -> dict[str, Any]:
        version = self._published(project.id)
        if version is None:
            return {"project": str(project.id), "triggered": 0}
        triggered = 0
        for automation in self.list_automations(project.id):
            if automation.get("enabled") is False:
                continue
            condition = automation.get("condition")
            if not isinstance(condition, dict):
                continue
            object_type = automation.get("objectType")
            if not isinstance(object_type, str):
                continue
            principal = self._principal(project.tenant_id)
            filters = self._filters(condition)
            if filters is None:
                continue
            page = ObjectService(self.session).list_objects(
                project.id, object_type, principal, filters=(filters,), limit=200
            )
            for item in page.items:
                for effect in automation.get("effects") or []:
                    if not isinstance(effect, dict) or effect.get("type") != "action":
                        continue
                    action = effect.get("action")
                    if not isinstance(action, str):
                        continue
                    parameters = self._parameters(effect.get("parameters"), object_type, item)
                    day = datetime.now(UTC).date().isoformat()
                    key = f"automation:{automation.get('apiName')}:{item.primary_key}:{day}"
                    try:
                        ActionService(self.session).execute(
                            project.id,
                            action,
                            parameters,
                            principal,
                            idempotency_key=key,
                        )
                    except Exception:
                        # One effect failing must not stop other automations.
                        self.session.rollback()
                        continue
                    self.session.add(
                        AuditEvent(
                            id=uuid7(),
                            tenant_id=project.tenant_id,
                            project_id=project.id,
                            actor_type=ActorType.SYSTEM.value,
                            event_type="automation.triggered",
                            resource_type="automation",
                            resource_id=str(automation.get("apiName")),
                            event_metadata={
                                "action": action,
                                "objectType": object_type,
                                "primaryKey": item.primary_key,
                            },
                        )
                    )
                    self.session.commit()
                    triggered += 1
        return {"project": str(project.id), "triggered": triggered}

    def run_all(self) -> dict[str, Any]:
        projects = self.session.scalars(
            select(Project).where(Project.status == ProjectStatus.ACTIVE.value)
        ).all()
        total = 0
        for project in projects:
            total += int(self.run_project(project).get("triggered", 0))
        return {"projects": len(projects), "triggered": total}

    @staticmethod
    def _filters(condition: dict[str, Any]) -> ObjectFilter | None:
        kind = condition.get("kind")
        if kind == "filter" and isinstance(condition.get("filter"), str):
            return ObjectFilter.parse(condition["filter"])
        if kind == "threshold":
            prop = condition.get("property")
            operator = condition.get("operator")
            value = condition.get("value")
            if isinstance(prop, str) and isinstance(operator, str) and isinstance(value, str):
                return ObjectFilter(prop, operator, value)
        return None

    @staticmethod
    def _parameters(
        raw: Any, object_type: str, item: Any
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if not isinstance(raw, dict):
            return result
        for name, value in raw.items():
            if value == "$object":
                result[name] = {"objectType": object_type, "primaryKey": item.primary_key}
            else:
                result[name] = value
        return result

    @staticmethod
    def _principal(tenant_id: uuid.UUID) -> Principal:
        return Principal(
            subject="system:automation",
            actor_type=ActorType.SYSTEM,
            roles=frozenset({Role.OWNER}),
            tenant_id=tenant_id,
            is_development=True,
        )

    def _published(self, project_id: uuid.UUID) -> OntologyVersion | None:
        return self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
