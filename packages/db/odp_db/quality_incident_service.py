"""Manufacturing quality incident investigation and closure state.

The service stitches together the objects that already exist in the
manufacturing demo (inspection → defects → batch → work order → machine) with
the governed action executions and evidence attachments, and derives a closure
checklist.  It never mutates data — all state transitions go through declared
actions and the normal approval/audit machinery.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.attachment_service import AttachmentService
from odp_db.event_service import EventService
from odp_db.models import (
    ActionExecution,
    AuditEvent,
    ObjectRecord,
    Project,
)
from odp_db.object_service import ObjectNotFound, ObjectService
from odp_db.ontology_service import ProjectNotFound

_ACTIVE_STATES = frozenset({"open", "quarantined", "reinspecting", "released", "closed"})


class QualityIncidentService:
    """Read-side aggregation for one manufacturing quality incident."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._objects = ObjectService(session)

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _active(
        self, project_id: uuid.UUID, object_type: str, primary_key: str
    ) -> ObjectRecord | None:
        return self.session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_id,
                ObjectRecord.object_type == object_type,
                ObjectRecord.primary_key == primary_key,
                ObjectRecord.deleted_at.is_(None),
            )
        )

    def _by_property(
        self, project_id: uuid.UUID, object_type: str, property_name: str, value: str
    ) -> list[ObjectRecord]:
        column = ObjectRecord.data[property_name].astext
        return list(
            self.session.scalars(
                select(ObjectRecord).where(
                    ObjectRecord.project_id == project_id,
                    ObjectRecord.object_type == object_type,
                    ObjectRecord.deleted_at.is_(None),
                    column == value,
                )
            ).all()
        )

    @staticmethod
    def _view(record: ObjectRecord | None) -> dict[str, Any] | None:
        if record is None:
            return None
        return {
            "id": str(record.id),
            "objectType": record.object_type,
            "primaryKey": record.primary_key,
            "title": record.title,
            "revision": record.revision,
            "data": dict(record.data),
        }

    def list_incidents(
        self, project_id: uuid.UUID, principal: Principal, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        rows = self.session.scalars(
            select(ObjectRecord)
            .where(
                ObjectRecord.project_id == project_id,
                ObjectRecord.object_type == "QualityIncident",
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.created_at.desc())
            .limit(min(max(limit, 1), 200))
        ).all()
        return [self._view(row) or {} for row in rows]

    def investigate(
        self,
        project_id: uuid.UUID,
        inspection_key: str,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)

        inspection = self._active(project_id, "QualityInspection", inspection_key)
        if inspection is None:
            raise ObjectNotFound("QualityInspection", inspection_key)

        data = inspection.data
        batch_key = str(data.get("batchId") or "")
        work_order_key = str(data.get("workOrderId") or "")
        batch = self._active(project_id, "Batch", batch_key) if batch_key else None
        work_order = (
            self._active(project_id, "WorkOrder", work_order_key) if work_order_key else None
        )
        defects = self._by_property(project_id, "Defect", "qualityInspectionId", inspection_key)
        incidents = self._by_property(
            project_id, "QualityIncident", "qualityInspectionId", inspection_key
        )
        incident = next(
            (
                item
                for item in incidents
                if str(item.data.get("status") or "") in _ACTIVE_STATES
            ),
            None,
        )

        machine: ObjectRecord | None = None
        if work_order_key:
            reports = self._by_property(
                project_id, "ProductionReport", "workOrderId", work_order_key
            )
            if reports:
                machine_key = str(reports[-1].data.get("machineId") or "")
                if machine_key:
                    machine = self._active(project_id, "Machine", machine_key)

        evidence = AttachmentService(self.session)
        attachments: list[dict[str, Any]] = []
        for record in (inspection, batch):
            if record is None:
                continue
            object_type = record.object_type
            primary_key = record.primary_key
            try:
                attachments.extend(
                    {**item, "objectType": object_type, "primaryKey": primary_key}
                    for item in evidence.list(project_id, object_type, primary_key, principal)
                )
            except Exception:
                continue

        timeline: list[dict[str, Any]] = []
        if batch is not None:
            try:
                page = EventService(self.session).timeline(
                    project_id, "Batch", batch.primary_key, principal, limit=30
                )
                items = page.get("events") or []
                timeline = [
                    item.to_dict() if hasattr(item, "to_dict") else dict(item) for item in items
                ]
            except Exception:
                timeline = []

        actions: list[dict[str, Any]] = []
        object_ids = {
            str(record.id)
            for record in (inspection, batch, work_order, incident)
            if record is not None
        }
        for execution in self.session.scalars(
            select(ActionExecution)
            .where(ActionExecution.project_id == project_id)
            .order_by(ActionExecution.created_at.desc())
            .limit(200)
        ).all():
            target_id = str(execution.target_object_id or "")
            if target_id not in object_ids:
                continue
            actions.append(
                {
                    "id": str(execution.id),
                    "actionType": execution.action_type,
                    "status": execution.status,
                    "targetObjectType": execution.target_object_type,
                    "targetPrimaryKey": execution.target_primary_key,
                    "createdAt": execution.created_at.isoformat(),
                    "result": execution.result,
                }
            )

        audits = [
            {
                "id": str(row.id),
                "eventType": row.event_type,
                "actorType": row.actor_type,
                "createdAt": row.created_at.isoformat(),
                "metadata": row.event_metadata or {},
            }
            for row in self.session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.project_id == project_id,
                    AuditEvent.resource_id.in_(sorted(object_ids)),
                )
                .order_by(AuditEvent.created_at.desc())
                .limit(50)
            ).all()
        ]

        batch_status = str((batch.data.get("status") if batch else "") or "")
        incident_status = str((incident.data.get("status") if incident else "") or "")
        reinspection_pass = any(
            str(row.data.get("result") or "") == "pass"
            and str(row.data.get("batchId") or "") == batch_key
            and row.id != inspection.id
            for row in self._by_property(project_id, "QualityInspection", "batchId", batch_key)
        )
        checklist = [
            {"step": "detect", "label": "失败检验记录", "done": str(data.get("result")) == "fail"},
            {"step": "defect", "label": "缺陷登记", "done": len(defects) > 0},
            {"step": "open", "label": "事故立案", "done": incident is not None},
            {
                "step": "quarantine",
                "label": "批次隔离（需审批）",
                "done": batch_status == "quarantined"
                or any(
                    item["actionType"] == "QuarantineBatch"
                    and item["status"] == "succeeded"
                    for item in actions
                ),
            },
            {"step": "reinspect", "label": "复检放行（需审批）", "done": batch_status == "released" and reinspection_pass},
            {"step": "close", "label": "事故关闭", "done": incident_status == "closed"},
        ]

        return {
            "inspection": self._view(inspection),
            "defects": [self._view(row) for row in defects],
            "batch": self._view(batch),
            "workOrder": self._view(work_order),
            "machine": self._view(machine),
            "incident": self._view(incident),
            "attachments": attachments,
            "timeline": timeline,
            "actions": actions,
            "audits": audits,
            "checklist": checklist,
            "closurePct": round(
                100 * sum(1 for item in checklist if item["done"]) / len(checklist)
            ),
        }
