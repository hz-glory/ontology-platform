"""FDE-defined automations: governed conditions, effects, and runtime control (R3-2)."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import (
    MANAGER_ROLES,
    MEMBER_ROLES,
    ActorType,
    OntologyVersionStatus,
    ProjectStatus,
    Role,
)
from odp_core.ids import uuid7
from odp_db.action_service import ActionService
from odp_db.function_service import FunctionService
from odp_db.models import (
    AuditEvent,
    Membership,
    ObjectMapping,
    OntologyVersion,
    Project,
    SyncRun,
)
from odp_db.notification_service import add_notification
from odp_db.object_service import ObjectFilter, ObjectService
from odp_db.ontology_service import ProjectNotFound

AUTOMATION_EVENTS = (
    "automation.triggered",
    "automation.failed",
    "automation.fallback",
    "automation.skipped",
    "automation.paused",
    "automation.resumed",
)


class AutomationService:
    """Evaluate published automations and execute their governed effects."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Contract surface
    # ------------------------------------------------------------------
    def _raw_automations(self, project_id: uuid.UUID) -> list[dict[str, Any]]:
        version = self._published(project_id)
        if version is None:
            return []
        automations = version.schema_json.get("spec", {}).get("automations") or []
        return [copy.deepcopy(item) for item in automations if isinstance(item, dict)]

    def list_automations(self, project_id: uuid.UUID) -> list[dict[str, Any]]:
        state = self._runtime_state(project_id)
        items: list[dict[str, Any]] = []
        for item in self._raw_automations(project_id):
            entry = copy.deepcopy(item)
            name = str(entry.get("apiName"))
            entry["runtime"] = state.get(name, {})
            items.append(entry)
        return items

    def get_automation(self, project_id: uuid.UUID, name: str, principal: Principal) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        for item in self.list_automations(project_id):
            if item.get("apiName") == name:
                return item
        raise AutomationNotFound(name)

    def history(
        self,
        project_id: uuid.UUID,
        name: str,
        principal: Principal,
        *,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        rows = self.session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.project_id == project_id,
                AuditEvent.resource_type == "automation",
                AuditEvent.resource_id == name,
                AuditEvent.event_type.in_(AUTOMATION_EVENTS),
            )
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(min(max(limit, 1), 200))
        ).all()
        return [
            {
                "id": str(row.id),
                "eventType": row.event_type,
                "createdAt": row.created_at.isoformat(),
                "actorType": row.actor_type,
                "actorId": row.actor_id,
                **(row.event_metadata or {}),
            }
            for row in rows
        ]

    def pause(
        self,
        project_id: uuid.UUID,
        name: str,
        principal: Principal,
        *,
        until: str | None,
        silence: bool = False,
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        project = self._project(project_id)
        automation = self.get_automation(project_id, name, principal)
        event_type = "automation.paused"
        self._audit(
            project,
            principal,
            event_type,
            name,
            {
                "automation": name,
                "silence": silence,
                "until": until,
                "pausedUntil": automation.get("pausedUntil"),
                "silenceUntil": automation.get("silenceUntil"),
            },
        )
        self.session.commit()
        return {"apiName": name, "paused": not silence, "silence": silence, "until": until}

    def resume(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        project = self._project(project_id)
        self.get_automation(project_id, name, principal)
        self._audit(
            project,
            principal,
            "automation.resumed",
            name,
            {"automation": name, "scope": "all"},
        )
        self.session.commit()
        return {"apiName": name, "paused": False, "silence": False}

    # ------------------------------------------------------------------
    # Evaluation
    # ------------------------------------------------------------------
    def run_project(
        self,
        project: Project,
        *,
        actor: Principal | None = None,
        only: str | None = None,
    ) -> dict[str, Any]:
        version = self._published(project.id)
        if version is None:
            return {"project": str(project.id), "triggered": 0}
        triggered = 0
        evaluated = 0
        skipped = 0
        for automation in self.list_automations(project.id):
            if automation.get("enabled") is False:
                continue
            name = str(automation.get("apiName"))
            if only is not None and name != only:
                continue
            principal = actor or self._principal(project.tenant_id)
            object_type = automation.get("objectType")
            if not isinstance(object_type, str):
                continue
            if actor is None:
                pause_state = self._runtime_state(project.id).get(name, {})
                reason = (
                    "paused"
                    if pause_state.get("paused")
                    else "silenced"
                    if pause_state.get("silenced")
                    else None
                )
                if reason:
                    self._skip(project, principal, name, reason, object_type)
                    skipped += 1
                    continue
            evaluated += 1
            condition = automation.get("condition")
            if not isinstance(condition, dict):
                continue
            filters = self._filters(condition, project.id, name)
            if filters is None:
                if actor is not None:
                    self._skip(project, principal, name, "condition-not-met", object_type)
                skipped += 1
                continue
            page = ObjectService(self.session).list_objects(
                project.id, object_type, principal, filters=tuple(filters), limit=200
            )
            for item in page.items:
                result = self._execute_effects(project, automation, item, principal)
                if result["triggered"]:
                    triggered += result["triggered"]
                else:
                    skipped += 1
        return {
            "project": str(project.id),
            "evaluated": evaluated,
            "triggered": triggered,
            "skipped": skipped,
        }

    def run_project_for(
        self, project: Project, name: str, principal: Principal
    ) -> dict[str, Any]:
        """Manual run of one automation with the caller's identity and audit trail."""

        automation = None
        for item in self.list_automations(project.id):
            if item.get("apiName") == name:
                automation = item
                break
        if automation is None:
            raise AutomationNotFound(name)
        if automation.get("enabled") is False:
            raise AutomationDisabled(name)
        before = self.run_project(project, actor=principal, only=name)
        return {"apiName": name, **before, "triggeredBy": principal.subject}

    def run_named(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        return self.run_project_for(self._project(project_id), name, principal)

    def run_all(self) -> dict[str, Any]:
        project_ids = self.session.scalars(
            select(Project.id).where(Project.status == ProjectStatus.ACTIVE.value)
        ).all()
        total = 0
        for project_id in project_ids:
            # A demo reset can remove a project between sweeps; always re-read it
            # and never let one stale row break the worker loop.
            project = self.session.get(Project, project_id)
            if project is None:
                continue
            try:
                total += int(self.run_project(project).get("triggered", 0))
            except Exception:
                self.session.rollback()
                continue
        return {"projects": len(project_ids), "triggered": total}

    # ------------------------------------------------------------------
    # Condition evaluation
    # ------------------------------------------------------------------
    def _filters(
        self, condition: dict[str, Any], project_id: uuid.UUID, automation_name: str
    ) -> list[ObjectFilter] | None:
        """Return all object predicates, or ``None`` when the condition is not met."""

        kind = condition.get("kind")
        if kind == "allOf":
            merged: list[ObjectFilter] = []
            for nested in condition.get("conditions") or []:
                if not isinstance(nested, dict):
                    return None
                part = self._filters(nested, project_id, automation_name)
                if part is None:
                    return None
                merged.extend(part)
            return merged
        if kind == "anyOf":
            usable: list[ObjectFilter] = []
            for nested in condition.get("conditions") or []:
                if not isinstance(nested, dict):
                    continue
                part = self._filters(nested, project_id, automation_name)
                if part is not None:
                    usable = part
                    break
            return usable
        if kind == "timeWindow":
            current = datetime.now(UTC).strftime("%H:%M")
            not_before = condition.get("notBefore")
            not_after = condition.get("notAfter")
            if isinstance(not_before, str) and current < not_before:
                return None
            if isinstance(not_after, str) and current > not_after:
                return None
            nested = condition.get("filter")
            return [ObjectFilter.parse(nested)] if isinstance(nested, str) else []
        if kind == "datasetRefresh":
            if not self._dataset_refreshed(project_id, str(condition.get("dataset")), automation_name):
                return None
            nested = condition.get("filter")
            return [ObjectFilter.parse(nested)] if isinstance(nested, str) else []
        if kind == "filter" and isinstance(condition.get("filter"), str):
            return [ObjectFilter.parse(condition["filter"])]
        if kind == "threshold":
            prop = condition.get("property")
            operator = condition.get("operator")
            value = condition.get("value")
            if isinstance(prop, str) and isinstance(operator, str) and isinstance(value, str):
                return [ObjectFilter(prop, operator, value)]
        return None

    def _dataset_refreshed(
        self, project_id: uuid.UUID, dataset: str, automation_name: str
    ) -> bool:
        mapping = self.session.scalar(
            select(ObjectMapping).where(
                ObjectMapping.project_id == project_id,
                ObjectMapping.name == dataset,
            )
        )
        if mapping is None:
            return False
        run = self.session.scalar(
            select(SyncRun)
            .where(
                SyncRun.mapping_id == mapping.id,
                SyncRun.status.in_(("succeeded", "partial")),
                SyncRun.finished_at.is_not(None),
            )
            .order_by(SyncRun.finished_at.desc(), SyncRun.id.desc())
            .limit(1)
        )
        if run is None or run.finished_at is None:
            return False
        last = self.session.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.project_id == project_id,
                AuditEvent.resource_type == "automation",
                AuditEvent.resource_id == automation_name,
                AuditEvent.event_type.in_(("automation.triggered", "automation.fallback")),
            )
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(1)
        )
        return last is None or run.finished_at > last.created_at

    # ------------------------------------------------------------------
    # Effects
    # ------------------------------------------------------------------
    def _execute_effects(
        self,
        project: Project,
        automation: dict[str, Any],
        item: Any,
        principal: Principal,
    ) -> dict[str, int]:
        triggered = 0
        failed = False
        for effect in automation.get("effects") or []:
            if not isinstance(effect, dict):
                continue
            try:
                if self._execute_effect(project, automation, effect, item, principal):
                    triggered += 1
            except Exception as exc:
                failed = True
                self.session.rollback()
                try:
                    self._audit(
                        project,
                        principal,
                        "automation.failed",
                        str(automation.get("apiName")),
                        {
                            "automation": automation.get("apiName"),
                            "effect": effect.get("type"),
                            "objectType": automation.get("objectType"),
                            "primaryKey": item.primary_key,
                            "error": str(exc)[:500],
                            "triggeredBy": principal.subject,
                        },
                    )
                    self.session.commit()
                except Exception:
                    self.session.rollback()
        if failed:
            for effect in automation.get("fallback") or []:
                if not isinstance(effect, dict):
                    continue
                try:
                    if self._execute_effect(project, automation, effect, item, principal):
                        triggered += 1
                        self._audit(
                            project,
                            principal,
                            "automation.fallback",
                            str(automation.get("apiName")),
                            {
                                "automation": automation.get("apiName"),
                                "effect": effect.get("type"),
                                "objectType": automation.get("objectType"),
                                "primaryKey": item.primary_key,
                                "triggeredBy": principal.subject,
                                "idempotencyKey": self._effect_key(automation, item, effect),
                            },
                        )
                        self.session.commit()
                except Exception:
                    self.session.rollback()
        return {"triggered": triggered}

    def _execute_effect(
        self,
        project: Project,
        automation: dict[str, Any],
        effect: dict[str, Any],
        item: Any,
        principal: Principal,
    ) -> bool:
        kind = effect.get("type")
        object_type = str(automation.get("objectType"))
        key = self._effect_key(automation, item, effect)
        if self.session.scalar(
            select(AuditEvent.id).where(
                AuditEvent.project_id == project.id,
                AuditEvent.resource_type == "automation",
                AuditEvent.resource_id == str(automation.get("apiName")),
                AuditEvent.event_type.in_(("automation.triggered", "automation.fallback")),
                AuditEvent.event_metadata["idempotencyKey"].astext == key,
            )
        ):
            return False
        parameters = self._parameters(effect.get("parameters"), object_type, item)
        if kind == "action":
            action = effect.get("action")
            if not isinstance(action, str):
                return False
            ActionService(self.session).execute(
                project.id, action, parameters, principal, idempotency_key=key
            )
        elif kind == "function":
            function = effect.get("function")
            if not isinstance(function, str):
                return False
            FunctionService(self.session).call(project.id, function, parameters, principal)
        elif kind == "notify":
            title = str(effect.get("title") or automation.get("displayName") or "自动化通知")
            body = self._message(str(effect.get("message") or ""), object_type, item)
            recipients = self._recipients(project.tenant_id, effect.get("recipients"))
            for user_id in recipients:
                add_notification(
                    self.session,
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    user_id=user_id,
                    kind="automation",
                    title=title,
                    body=body,
                    resource_type="automation",
                    resource_id=str(automation.get("apiName")),
                    metadata={
                        "automation": automation.get("apiName"),
                        "objectType": object_type,
                        "primaryKey": item.primary_key,
                    },
                )
        else:
            return False
        self._audit(
            project,
            principal,
            "automation.triggered",
            str(automation.get("apiName")),
            {
                "automation": automation.get("apiName"),
                "effect": kind,
                "objectType": object_type,
                "primaryKey": item.primary_key,
                "triggeredBy": principal.subject,
                "actorType": principal.actor_type.value,
                "idempotencyKey": key,
            },
        )
        self.session.commit()
        return True

    @staticmethod
    def _effect_key(
        automation: dict[str, Any], item: Any, effect: dict[str, Any]
    ) -> str:
        day = datetime.now(UTC).date().isoformat()
        serialized = json.dumps(effect, sort_keys=True, default=str, ensure_ascii=False)
        fingerprint = hashlib.sha1(serialized.encode()).hexdigest()[:12]
        return (
            f"automation:{automation.get('apiName')}:{item.primary_key}:"
            f"{effect.get('type')}:{fingerprint}:{day}"
        )

    @staticmethod
    def _parameters(raw: Any, object_type: str, item: Any) -> dict[str, Any]:
        result: dict[str, Any] = {}
        if not isinstance(raw, dict):
            return result
        for name, value in raw.items():
            if value == "$object":
                result[name] = {"objectType": object_type, "primaryKey": item.primary_key}
            elif isinstance(value, str) and value.startswith("$object."):
                result[name] = item.data.get(value.removeprefix("$object."))
            else:
                result[name] = value
        return result

    @staticmethod
    def _message(raw: str, object_type: str, item: Any) -> str:
        return raw.replace("$objectType", object_type).replace("$primaryKey", item.primary_key)

    def _recipients(
        self, tenant_id: uuid.UUID, raw: Any
    ) -> list[uuid.UUID | None]:
        if not isinstance(raw, list) or not raw:
            return [None]
        roles = [str(item).lower() for item in raw if str(item).lower() in {r.value for r in Role}]
        user_ids: list[uuid.UUID | None] = []
        for entry in raw:
            try:
                user_ids.append(uuid.UUID(str(entry)))
            except ValueError:
                continue
        if roles:
            user_ids.extend(
                self.session.scalars(
                    select(Membership.user_id).where(
                        Membership.tenant_id == tenant_id,
                        Membership.role.in_(roles),
                        Membership.status == "active",
                    )
                ).all()
            )
        return list(dict.fromkeys(user_ids)) or [None]

    # ------------------------------------------------------------------
    # Runtime state and audit helpers
    # ------------------------------------------------------------------
    def _runtime_state(self, project_id: uuid.UUID) -> dict[str, dict[str, Any]]:
        now = datetime.now(UTC)
        state: dict[str, dict[str, Any]] = {}
        for automation in self._raw_automations(project_id):
            name = str(automation.get("apiName"))
            paused_until = self._timestamp(automation.get("pausedUntil"))
            silence_until = self._timestamp(automation.get("silenceUntil"))
            rows = self.session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.project_id == project_id,
                    AuditEvent.resource_type == "automation",
                    AuditEvent.resource_id == name,
                    AuditEvent.event_type.in_(("automation.paused", "automation.resumed")),
                )
                .order_by(AuditEvent.created_at, AuditEvent.id)
            ).all()
            paused = paused_until is not None and paused_until > now
            silenced = silence_until is not None and silence_until > now
            for row in rows:
                if row.event_type == "automation.resumed":
                    paused = False
                    silenced = False
                    continue
                metadata = row.event_metadata or {}
                until = self._timestamp(metadata.get("until"))
                active = until is None or until > now
                if not active:
                    continue
                if metadata.get("silence"):
                    silenced = True
                else:
                    paused = True
            state[name] = {"paused": paused, "silenced": silenced}
        return state

    @staticmethod
    def _timestamp(value: Any) -> datetime | None:
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)

    def _skip(
        self,
        project: Project,
        principal: Principal,
        name: str,
        reason: str,
        object_type: str,
    ) -> None:
        self._audit(
            project,
            principal,
            "automation.skipped",
            name,
            {
                "automation": name,
                "reason": reason,
                "objectType": object_type,
                "triggeredBy": principal.subject,
            },
        )
        self.session.commit()

    def _audit(
        self,
        project: Project,
        principal: Principal,
        event_type: str,
        resource_id: str,
        metadata: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="automation",
                resource_id=resource_id,
                event_metadata=metadata,
            )
        )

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

    def _project(self, project_id: uuid.UUID) -> Project:
        project = self.session.get(Project, project_id)
        if project is None:
            raise ProjectNotFound(project_id)
        return project


class AutomationNotFound(ValueError):
    code = "AUTOMATION_NOT_FOUND"
    status_code = 404

    def __init__(self, name: str) -> None:
        super().__init__(f"automation not found: {name}")


class AutomationDisabled(ValueError):
    code = "AUTOMATION_DISABLED"
    status_code = 409

    def __init__(self, name: str) -> None:
        super().__init__(f"automation is disabled: {name}")
