"""Predictive equipment risk investigation and maintenance closure.

Read-only aggregation around a machine: downtime history, maintenance orders,
production reports, the published ``GetMachineOee`` query and a governed
``EquipmentRisk`` object.  Closure steps are derived from action history so a
later state change never erases an already-completed step.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.event_service import EventService
from odp_db.models import ActionExecution, AuditEvent, ObjectRecord, Project
from odp_db.object_service import ObjectNotFound
from odp_db.ontology_service import ProjectNotFound
from odp_db.query_service import QueryService

_ACTIVE_STATES = frozenset({"detected", "assessing", "scheduled", "mitigated", "closed"})


class EquipmentRiskService:
    """Read-side aggregation for one predictive equipment risk."""

    def __init__(self, session: Session) -> None:
        self.session = session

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
        self, project_id: uuid.UUID, object_type: str, property_name: str, value: str, *, limit: int = 200
    ) -> list[ObjectRecord]:
        column = ObjectRecord.data[property_name].astext
        return list(
            self.session.scalars(
                select(ObjectRecord)
                .where(
                    ObjectRecord.project_id == project_id,
                    ObjectRecord.object_type == object_type,
                    ObjectRecord.deleted_at.is_(None),
                    column == value,
                )
                .order_by(ObjectRecord.primary_key)
                .limit(limit)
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

    def list_risks(
        self, project_id: uuid.UUID, principal: Principal, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        rows = self.session.scalars(
            select(ObjectRecord)
            .where(
                ObjectRecord.project_id == project_id,
                ObjectRecord.object_type == "EquipmentRisk",
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.created_at.desc())
            .limit(min(max(limit, 1), 200))
        ).all()
        return [self._view(row) or {} for row in rows]

    def investigate(
        self, project_id: uuid.UUID, machine_key: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)

        machine = self._active(project_id, "Machine", machine_key)
        if machine is None:
            raise ObjectNotFound("Machine", machine_key)

        downtime = self._by_property(project_id, "DowntimeEvent", "machineId", machine_key)
        maintenance = self._by_property(project_id, "MaintenanceOrder", "machineId", machine_key)
        reports = self._by_property(project_id, "ProductionReport", "machineId", machine_key, limit=100)

        risks = self._by_property(project_id, "EquipmentRisk", "machineId", machine_key)
        risk = next(
            (item for item in risks if str(item.data.get("status") or "") in _ACTIVE_STATES),
            None,
        )

        # Bounded OEE window covering the deterministic demo year.
        today = date.today()
        oee: dict[str, Any] | None = None
        try:
            result = QueryService(self.session, timeout_ms=60_000).run(
                project_id,
                "GetMachineOee",
                {
                    "machineId": machine_key,
                    "fromDate": (today - timedelta(days=365)).isoformat(),
                    "toDate": today.isoformat(),
                },
                principal,
                limit=1,
            )
            rows = result.result if isinstance(result.result, list) else [result.result]
            oee = dict(rows[0]) if rows and isinstance(rows[0], dict) else None
        except Exception:
            oee = None

        timeline: list[dict[str, Any]] = []
        try:
            page = EventService(self.session).timeline(
                project_id, "Machine", machine.primary_key, principal, limit=30
            )
            timeline = [
                item.to_dict() if hasattr(item, "to_dict") else dict(item)
                for item in (page.get("events") or [])
            ]
        except Exception:
            timeline = []

        object_ids = {
            str(record.id) for record in (machine, risk) if record is not None
        }
        actions: list[dict[str, Any]] = []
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
                    "createdAt": execution.created_at.isoformat(),
                }
            )

        audits = [
            {
                "id": str(row.id),
                "eventType": row.event_type,
                "createdAt": row.created_at.isoformat(),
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

        succeeded = {item["actionType"] for item in actions if item["status"] == "succeeded"}
        latest_order = next(
            (item for item in reversed(maintenance) if str(item.data.get("status")) in {"scheduled", "in_progress", "completed"}),
            None,
        )
        checklist = [
            {"step": "detect", "label": "预测风险识别", "done": risk is not None},
            {"step": "evidence", "label": "OEE 与停机证据", "done": oee is not None},
            {
                "step": "schedule",
                "label": "预测性维修排程（需审批）",
                "done": "SchedulePredictiveMaintenance" in succeeded or bool(latest_order),
            },
            {
                "step": "complete",
                "label": "维修执行完成",
                "done": "CompleteMaintenanceOrder" in succeeded
                or bool(
                    latest_order and str(latest_order.data.get("status")) == "completed"
                ),
            },
            {
                "step": "verify",
                "label": "OEE 验证与风险关闭",
                "done": risk is not None and str(risk.data.get("status")) == "closed",
            },
        ]
        return {
            "machine": self._view(machine),
            "risk": self._view(risk),
            "downtime": [self._view(row) for row in downtime[:30]],
            "maintenance": [self._view(row) for row in maintenance[:30]],
            "reports": [self._view(row) for row in reports[:20]],
            "maintenanceOrder": self._view(latest_order),
            "oee": oee,
            "timeline": timeline,
            "actions": actions,
            "audits": audits,
            "checklist": checklist,
            "closurePct": round(
                100 * sum(1 for item in checklist if item["done"]) / len(checklist)
            ),
        }
