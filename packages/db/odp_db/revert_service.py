"""General revert for action submissions.

Unlike declared compensation (which runs a business-authored action), a revert
reconstructs the pre-execution state of the objects and links an action edited
and writes it back as a *new*, fully audited execution. Declared side effects
get one compensating ``<topic>.withdraw`` outbox event each (idempotent), so
external systems can undo the original effect through the normal delivery /
DLQ / replay path; an external consumer must implement the withdraw operation.

A revert is only safe while the affected records still have the revision the
original execution produced.  If anything else has edited them since, the
revert is rejected unless ``force`` is requested (which overwrites the current
values with the recorded before-state).
"""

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
from odp_core.enums import OPERATOR_ROLES
from odp_core.ids import uuid7
from odp_db.models import (
    ActionExecution,
    AuditEvent,
    ObjectLink,
    ObjectRecord,
    Project,
)
from odp_db.object_service import ObjectService, ObjectView
from odp_db.outbox_service import emit_withdrawal_events

REVERT_ACTION_TYPE = "system:revert"
_OBJECT_EVENTS = frozenset({"object.created", "object.updated", "object.archived"})


class RevertServiceError(Exception):
    """Base error for revert operations."""

    code = "REVERT_ERROR"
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


class ExecutionNotFound(RevertServiceError):
    code = "ACTION_EXECUTION_NOT_FOUND"
    status_code = 404

    def __init__(self, execution_id: uuid.UUID) -> None:
        super().__init__(
            "action execution not found",
            details=[{"executionId": str(execution_id)}],
        )


class ExecutionNotSucceeded(RevertServiceError):
    code = "REVERT_EXECUTION_NOT_SUCCEEDED"
    status_code = 409

    def __init__(self, status: str) -> None:
        super().__init__(
            "only succeeded executions can be reverted",
            details=[{"status": status}],
        )


class RevertAlreadyExists(RevertServiceError):
    code = "REVERT_ALREADY_EXISTS"
    status_code = 409

    def __init__(self, revert_id: uuid.UUID, status: str) -> None:
        super().__init__(
            "execution has already been reverted",
            details=[{"revertExecutionId": str(revert_id), "status": status}],
        )


class RevertSnapshotUnavailable(RevertServiceError):
    code = "REVERT_SNAPSHOT_UNAVAILABLE"
    status_code = 409

    def __init__(self, reason: str) -> None:
        super().__init__(
            "cannot reconstruct the pre-execution state",
            details=[{"reason": reason}],
        )


class RevertRevisionConflict(RevertServiceError):
    code = "REVERT_REVISION_CONFLICT"
    status_code = 409

    def __init__(self, conflicts: list[dict[str, Any]]) -> None:
        super().__init__(
            "records changed after the original execution; refresh or force the revert",
            details=conflicts,
        )


class RevertConflict(RevertServiceError):
    code = "REVERT_CONFLICT"
    status_code = 409

    def __init__(self, execution_id: uuid.UUID) -> None:
        super().__init__(
            "a revert with this idempotency key already belongs to another execution",
            details=[{"executionId": str(execution_id)}],
        )


class RevertService:
    """Plan and apply governed reverts of succeeded action executions."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._objects = ObjectService(session)

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise RevertServiceError("project not found", details=[{"projectId": str(project_id)}])
        return project

    def _execution(
        self, project_id: uuid.UUID, execution_id: uuid.UUID, principal: Principal
    ) -> tuple[Project, ActionExecution]:
        project = self._project(project_id, principal)
        execution = self.session.scalar(
            select(ActionExecution).where(
                ActionExecution.id == execution_id,
                ActionExecution.project_id == project.id,
            )
        )
        if execution is None:
            raise ExecutionNotFound(execution_id)
        return project, execution

    def _audit_events(self, execution: ActionExecution) -> list[AuditEvent]:
        by_id: list[AuditEvent] = []
        if execution.audit_event_ids:
            by_id = list(
                self.session.scalars(
                    select(AuditEvent).where(AuditEvent.id.in_(execution.audit_event_ids))
                ).all()
            )
        by_metadata = list(
            self.session.scalars(
                select(AuditEvent).where(
                    AuditEvent.project_id == execution.project_id,
                    AuditEvent.event_type.in_(_OBJECT_EVENTS),
                    AuditEvent.event_metadata["actionExecutionId"].astext == str(execution.id),
                )
            ).all()
        )
        seen: set[uuid.UUID] = set()
        events: list[AuditEvent] = []
        for event in by_id + by_metadata:
            if event.id in seen or event.event_type not in _OBJECT_EVENTS:
                continue
            seen.add(event.id)
            events.append(event)
        events.sort(key=lambda event: (event.created_at, str(event.id)))
        return events

    def _object_plan(
        self,
        project: Project,
        execution: ActionExecution,
        *,
        force: bool,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        grouped: dict[str, list[AuditEvent]] = {}
        for event in self._audit_events(execution):
            key = str((event.event_metadata or {}).get("primaryKey") or "")
            if not key:
                continue
            grouped.setdefault(key, []).append(event)

        plan: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        for primary_key, events in sorted(grouped.items()):
            first, last = events[0], events[-1]
            before = first.before if isinstance(first.before, dict) else None
            after = last.after if isinstance(last.after, dict) else None
            if after is None:
                continue
            object_type = str((last.event_metadata or {}).get("objectType") or "")
            if not object_type or not isinstance(after.get("data"), dict):
                continue

            record = self.session.scalar(
                select(ObjectRecord).where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.object_type == object_type,
                    ObjectRecord.primary_key == primary_key,
                )
            )
            if record is None:
                conflicts.append(
                    {
                        "objectType": object_type,
                        "primaryKey": primary_key,
                        "reason": "record no longer exists",
                    }
                )
                continue

            if first.event_type == "object.created":
                action = "archive"
            elif first.event_type == "object.archived":
                action = "restore"
            else:
                action = "update"

            expected_revision = int(after.get("revision") or 0)
            if record.revision != expected_revision and not force:
                conflicts.append(
                    {
                        "objectType": object_type,
                        "primaryKey": primary_key,
                        "reason": "record was edited after the original execution",
                        "expectedRevision": expected_revision,
                        "actualRevision": record.revision,
                    }
                )
                continue

            plan.append(
                {
                    "action": action,
                    "objectType": object_type,
                    "primaryKey": primary_key,
                    "recordId": str(record.id),
                    "expectedRevision": expected_revision,
                    "beforeRevision": record.revision,
                    "beforeData": copy.deepcopy(before.get("data") if before else None),
                    "beforeTitle": before.get("title") if before else None,
                    "afterRevision": int(after.get("revision") or 0),
                }
            )
        return plan, conflicts

    def _link_plan(
        self, execution: ActionExecution
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        result = execution.result if isinstance(execution.result, dict) else {}
        raw_rules = result.get("rules")
        rules = raw_rules if isinstance(raw_rules, list) else []
        plan: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for index, rule in enumerate(rules):
            if not isinstance(rule, dict):
                continue
            rule_type = rule.get("type")
            if rule_type not in {"createLink", "deleteLink"}:
                continue
            link_type = rule.get("linkType")
            from_id = rule.get("from")
            to_id = rule.get("to")
            if not all(isinstance(value, str) for value in (link_type, from_id, to_id)):
                skipped.append({"index": index, "reason": "incomplete link rule"})
                continue
            plan.append(
                {
                    "action": "delete" if rule_type == "createLink" else "create",
                    "linkType": link_type,
                    "from": from_id,
                    "to": to_id,
                }
            )
        return plan, skipped

    def build_plan(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        principal: Principal,
        *,
        force: bool = False,
    ) -> dict[str, Any]:
        require_role(principal, OPERATOR_ROLES)
        _, execution = self._execution(project_id, execution_id, principal)
        if execution.status != "succeeded":
            raise ExecutionNotSucceeded(execution.status)
        objects, object_conflicts = self._object_plan(
            self._project(project_id, principal), execution, force=force
        )
        links, skipped_links = self._link_plan(execution)
        return {
            "executionId": str(execution.id),
            "actionType": execution.action_type,
            "objects": objects,
            "links": links,
            "conflicts": object_conflicts,
            "skippedLinks": skipped_links,
            "canRevert": bool(objects or links) and (force or not object_conflicts),
            "note": "Already delivered side effects are not undone.",
        }

    def revert(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        principal: Principal,
        *,
        idempotency_key: str,
        reason: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        require_role(principal, OPERATOR_ROLES)
        if not idempotency_key or len(idempotency_key) > 255:
            raise RevertServiceError(
                "Idempotency-Key must be 1..255 characters",
                details=[{"header": "Idempotency-Key"}],
            )

        project, execution = self._execution(project_id, execution_id, principal)
        if execution.status != "succeeded":
            raise ExecutionNotSucceeded(execution.status)

        existing = self.session.scalar(
            select(ActionExecution).where(
                ActionExecution.project_id == project.id,
                ActionExecution.action_type == REVERT_ACTION_TYPE,
                ActionExecution.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            if existing.reverts_execution_id != execution.id:
                raise RevertConflict(existing.reverts_execution_id or execution.id)
            return self._view(existing)

        in_flight = self.session.scalar(
            select(ActionExecution).where(
                ActionExecution.reverts_execution_id == execution.id,
                ActionExecution.status.in_(
                    ("pending", "running", "succeeded", "pending_approval", "approved")
                ),
            )
        )
        if in_flight is not None:
            raise RevertAlreadyExists(in_flight.id, in_flight.status)

        plan = self.build_plan(project_id, execution_id, principal, force=force)
        if plan["conflicts"] and not force:
            raise RevertRevisionConflict(plan["conflicts"])
        if not plan["objects"] and not plan["links"]:
            raise RevertSnapshotUnavailable(
                "no object or link edits could be reconstructed from the execution"
            )

        now = datetime.now(UTC)
        request_payload = {
            "originalExecutionId": str(execution.id),
            "reason": (reason or "").strip() or None,
            "force": force,
        }
        request_hash = hashlib.sha256(
            json.dumps(request_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

        revert_id = uuid7()
        reverted_objects: list[dict[str, Any]] = []
        reverted_links: list[dict[str, Any]] = []
        skipped_links: list[dict[str, Any]] = list(plan["skippedLinks"])
        audit_ids: list[str] = []

        for item in plan["objects"]:
            record = self.session.scalar(
                select(ObjectRecord).where(ObjectRecord.id == uuid.UUID(item["recordId"]))
            )
            if record is None:
                continue
            before_view = ObjectView.from_record(record)
            action = item["action"]
            if action == "update":
                data = item["beforeData"]
                if data is None:
                    skipped_links.append(
                        {"objectType": item["objectType"], "reason": "no before data snapshot"}
                    )
                    continue
                record.data = copy.deepcopy(data)
                if item["beforeTitle"] is not None:
                    record.title = str(item["beforeTitle"])
            elif action == "archive":
                record.deleted_at = now
            elif action == "restore":
                record.deleted_at = None
            record.revision += 1
            record.updated_at = now
            self.session.flush()

            after_view = ObjectView.from_record(record)
            audit = AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="object.reverted",
                resource_type="object",
                resource_id=str(record.id),
                before=before_view.to_dict(),
                after=after_view.to_dict(),
                event_metadata={
                    "objectType": item["objectType"],
                    "primaryKey": item["primaryKey"],
                    "idempotencyKey": idempotency_key,
                    "actionExecutionId": str(revert_id),
                    "originalExecutionId": str(execution.id),
                },
            )
            self.session.add(audit)
            audit_ids.append(str(audit.id))
            self._objects._outbox(
                project,
                f"odp.object.{action}",
                after_view,
                REVERT_ACTION_TYPE,
                idempotency_key,
            )
            reverted_objects.append(
                {
                    "objectType": item["objectType"],
                    "primaryKey": item["primaryKey"],
                    "action": action,
                    "revision": record.revision,
                }
            )

        for item in plan["links"]:
            link = self.session.scalar(
                select(ObjectLink).where(
                    ObjectLink.project_id == project.id,
                    ObjectLink.link_type == item["linkType"],
                    ObjectLink.from_object_id == uuid.UUID(item["from"]),
                    ObjectLink.to_object_id == uuid.UUID(item["to"]),
                )
            )
            if item["action"] == "delete":
                if link is not None:
                    self.session.delete(link)
                    reverted_links.append({**item, "status": "deleted"})
                else:
                    skipped_links.append({**item, "reason": "link no longer exists"})
            else:
                if link is not None:
                    skipped_links.append({**item, "reason": "link already exists"})
                else:
                    self.session.add(
                        ObjectLink(
                            id=uuid7(),
                            tenant_id=project.tenant_id,
                            project_id=project.id,
                            link_type=item["linkType"],
                            from_object_id=uuid.UUID(item["from"]),
                            to_object_id=uuid.UUID(item["to"]),
                            data={},
                        )
                    )
                    reverted_links.append({**item, "status": "created"})

        result: dict[str, Any] = {
            "objects": reverted_objects,
            "links": reverted_links,
        }
        if skipped_links:
            result["skipped"] = skipped_links
        reason_value = request_payload.get("reason")
        withdrawal_reason = reason_value if isinstance(reason_value, str) else None
        withdrawals = emit_withdrawal_events(
            self.session,
            project,
            execution.id,
            execution.result if isinstance(execution.result, dict) else None,
            revert_id,
            reason=withdrawal_reason,
        )
        if withdrawals:
            result["withdrawals"] = withdrawals

        revert_execution = ActionExecution(
            id=revert_id,
            tenant_id=project.tenant_id,
            project_id=project.id,
            action_type=REVERT_ACTION_TYPE,
            action_version=1,
            action_config={},
            status="succeeded",
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            target_object_type=execution.target_object_type,
            target_object_id=execution.target_object_id,
            target_primary_key=execution.target_primary_key,
            actor_type=principal.actor_type.value,
            actor_id=principal.actor_id,
            actor_subject=principal.subject,
            input=request_payload,
            result=result,
            error=None,
            audit_event_ids=audit_ids,
            started_at=now,
            finished_at=now,
            reverts_execution_id=execution.id,
        )
        self.session.add(revert_execution)
        self.session.flush()

        source_audit = AuditEvent(
            id=uuid7(),
            tenant_id=project.tenant_id,
            project_id=project.id,
            actor_type=principal.actor_type.value,
            actor_id=principal.actor_id,
            event_type="action.reverted",
            resource_type="action_execution",
            resource_id=str(execution.id),
            before=None,
            after={
                "revertExecutionId": str(revert_id),
                "reason": request_payload["reason"],
                "force": force,
            },
            event_metadata={
                "actionExecutionId": str(revert_id),
                "originalExecutionId": str(execution.id),
            },
        )
        self.session.add(source_audit)
        revert_execution.audit_event_ids.append(str(source_audit.id))
        self.session.commit()
        return self._view(revert_execution)

    def _view(self, execution: ActionExecution) -> dict[str, Any]:
        target: dict[str, Any] | None = None
        if execution.target_object_type and execution.target_primary_key:
            record = None
            if execution.target_object_id is not None:
                record = self.session.get(ObjectRecord, execution.target_object_id)
            target = {
                "id": str(execution.target_object_id) if execution.target_object_id else "",
                "objectType": execution.target_object_type,
                "primaryKey": execution.target_primary_key,
                "title": record.title if record is not None else execution.target_primary_key,
                "revision": record.revision if record is not None else 0,
            }
        return {
            "id": str(execution.id),
            "actionType": execution.action_type,
            "actionVersion": execution.action_version,
            "status": execution.status,
            "target": target,
            "parameters": copy.deepcopy(execution.input),
            "result": copy.deepcopy(execution.result),
            "error": copy.deepcopy(execution.error),
            "auditEventIds": list(execution.audit_event_ids),
            "approval": None,
            "requestedBy": execution.actor_subject,
            "createdAt": execution.created_at.isoformat(),
            "updatedAt": execution.updated_at.isoformat(),
            "compensatesExecutionId": (
                str(execution.compensates_execution_id)
                if execution.compensates_execution_id
                else None
            ),
            "compensatedByExecutionId": None,
            "compensationReason": execution.compensation_reason,
            "compensation": None,
            "revertsExecutionId": (
                str(execution.reverts_execution_id)
                if execution.reverts_execution_id
                else None
            ),
            "revertedByExecutionId": None,
        }
