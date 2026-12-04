"""Order fulfillment risk investigation and recovery closure.

Read-only aggregation around a customer sales order: the published
``GetSalesOrderFulfillment`` query, downstream production/work/batch/quality
objects, a governed ``FulfillmentRisk`` object, and execution history.  Closure
steps are derived from executions so a later state change never erases an
already-completed step.
"""

from __future__ import annotations

import uuid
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

_ACTIVE_STATES = frozenset({"detected", "assessing", "response_approved", "resolved", "closed"})


class FulfillmentRiskService:
    """Read-side aggregation for one customer order fulfillment risk."""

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
                ObjectRecord.object_type == "FulfillmentRisk",
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.created_at.desc())
            .limit(min(max(limit, 1), 200))
        ).all()
        return [self._view(row) or {} for row in rows]

    def investigate(
        self, project_id: uuid.UUID, sales_order_key: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)

        order = self._active(project_id, "SalesOrder", sales_order_key)
        if order is None:
            raise ObjectNotFound("SalesOrder", sales_order_key)
        customer_id = str(order.data.get("customerId") or "")
        customer = self._active(project_id, "Customer", customer_id) if customer_id else None
        lines = self._by_property(project_id, "SalesOrderLine", "salesOrderId", sales_order_key)
        production = self._by_property(project_id, "ProductionOrder", "salesOrderId", sales_order_key)
        work_orders: list[ObjectRecord] = []
        batches: list[ObjectRecord] = []
        inspections: list[ObjectRecord] = []
        defects: list[ObjectRecord] = []
        for item in production:
            for work_order in self._by_property(
                project_id, "WorkOrder", "productionOrderId", str(item.data.get("productionOrderId") or ""), limit=20
            ):
                if work_order in work_orders:
                    continue
                work_orders.append(work_order)
                for batch in self._by_property(
                    project_id, "Batch", "workOrderId", str(work_order.data.get("workOrderId") or ""), limit=20
                ):
                    if batch not in batches:
                        batches.append(batch)
                for inspection in self._by_property(
                    project_id,
                    "QualityInspection",
                    "workOrderId",
                    str(work_order.data.get("workOrderId") or ""),
                    limit=20,
                ):
                    if inspection in inspections:
                        continue
                    inspections.append(inspection)
                    for defect in self._by_property(
                        project_id,
                        "Defect",
                        "qualityInspectionId",
                        str(inspection.data.get("qualityInspectionId") or ""),
                        limit=20,
                    ):
                        if defect not in defects:
                            defects.append(defect)

        risks = self._by_property(project_id, "FulfillmentRisk", "salesOrderId", sales_order_key)
        risk = next(
            (item for item in risks if str(item.data.get("status") or "") in _ACTIVE_STATES),
            None,
        )

        fulfillment: dict[str, Any] | None = None
        try:
            result = QueryService(self.session, timeout_ms=60_000).run(
                project_id,
                "GetSalesOrderFulfillment",
                {"salesOrderId": sales_order_key},
                principal,
                limit=1,
            )
            rows = result.result if isinstance(result.result, list) else [result.result]
            fulfillment = dict(rows[0]) if rows and isinstance(rows[0], dict) else None
        except Exception:
            fulfillment = None

        timeline: list[dict[str, Any]] = []
        try:
            page = EventService(self.session).timeline(
                project_id, "SalesOrder", order.primary_key, principal, limit=30
            )
            timeline = [
                item.to_dict() if hasattr(item, "to_dict") else dict(item)
                for item in (page.get("events") or [])
            ]
        except Exception:
            timeline = []

        object_ids = {
            str(record.id)
            for record in (order, customer, risk, *production)
            if record is not None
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
        checklist = [
            {"step": "detect", "label": "履约风险识别", "done": risk is not None},
            {"step": "evidence", "label": "履约查询与链路证据", "done": fulfillment is not None},
            {
                "step": "expedite",
                "label": "生产加急（需审批）",
                "done": "ExpediteProductionOrder" in succeeded,
            },
            {
                "step": "promise",
                "label": "客户承诺更新",
                "done": "ConfirmPromiseToCustomer" in succeeded,
            },
            {
                "step": "close",
                "label": "风险关闭",
                "done": risk is not None and str(risk.data.get("status")) == "closed",
            },
        ]
        return {
            "salesOrder": self._view(order),
            "customer": self._view(customer),
            "lines": [self._view(row) for row in lines],
            "productionOrders": [self._view(row) for row in production[:20]],
            "workOrders": [self._view(row) for row in work_orders[:20]],
            "batches": [self._view(row) for row in batches[:20]],
            "inspections": [self._view(row) for row in inspections[:20]],
            "defects": [self._view(row) for row in defects[:20]],
            "fulfillment": fulfillment,
            "risk": self._view(risk),
            "timeline": timeline,
            "actions": actions,
            "audits": audits,
            "checklist": checklist,
            "closurePct": round(
                100 * sum(1 for item in checklist if item["done"]) / len(checklist)
            ),
        }
