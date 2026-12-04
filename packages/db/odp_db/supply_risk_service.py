"""Supply-chain risk investigation and response closure.

The service joins a delayed purchase order with its supplier, lines, materials,
inventory, downstream production/customer orders and the published
``GetSupplierQualityScorecard`` query, then derives a closure checklist from
governed action executions.  It is read-only: every response is a declared
action going through preview, approval, audit and outbox side effects.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.event_service import EventService
from odp_db.models import (
    ActionExecution,
    AuditEvent,
    ObjectRecord,
    Project,
)
from odp_db.object_service import ObjectNotFound
from odp_db.ontology_service import ProjectNotFound
from odp_db.query_service import QueryService

_ACTIVE_STATES = frozenset({"open", "assessing", "response_approved", "resolved", "closed"})
_RESPONSE_ACTIONS = frozenset({"ExpeditePurchaseOrder", "AssignAlternateSupplier"})


def numberish(value: Any) -> float:
    """Best-effort numeric coercion for metadata-derived values."""

    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return 0.0


class SupplyRiskService:
    """Read-side aggregation for one supply risk incident."""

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

    def list_incidents(
        self, project_id: uuid.UUID, principal: Principal, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        rows = self.session.scalars(
            select(ObjectRecord)
            .where(
                ObjectRecord.project_id == project_id,
                ObjectRecord.object_type == "SupplyRiskIncident",
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.created_at.desc())
            .limit(min(max(limit, 1), 200))
        ).all()
        return [self._view(row) or {} for row in rows]

    @staticmethod
    def _delay_days(value: Any) -> int:
        if not isinstance(value, str) or not value:
            return 0
        try:
            expected = date.fromisoformat(value[:10])
        except ValueError:
            return 0
        return max(0, (datetime.now(UTC).date() - expected).days)

    def investigate(
        self,
        project_id: uuid.UUID,
        purchase_order_key: str,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)

        order = self._active(project_id, "PurchaseOrder", purchase_order_key)
        if order is None:
            raise ObjectNotFound("PurchaseOrder", purchase_order_key)
        supplier_id = str(order.data.get("supplierId") or "")
        supplier = self._active(project_id, "Supplier", supplier_id) if supplier_id else None
        lines = self._by_property(project_id, "PurchaseOrderLine", "purchaseOrderId", purchase_order_key)

        material_ids = {str(line.data.get("materialId") or "") for line in lines}
        material_ids.discard("")
        materials = [
            record
            for material_id in sorted(material_ids)
            if (record := self._active(project_id, "Material", material_id)) is not None
        ]
        inventory: list[ObjectRecord] = []
        for material_id in sorted(material_ids):
            inventory.extend(
                self._by_property(project_id, "InventoryBalance", "materialId", material_id, limit=20)
            )

        products: list[ObjectRecord] = []
        production_orders: list[ObjectRecord] = []
        sales_orders: list[ObjectRecord] = []
        for material_id in sorted(material_ids):
            for product in self._by_property(project_id, "Product", "materialId", material_id, limit=20):
                if product in products:
                    continue
                products.append(product)
                for production in self._by_property(
                    project_id, "ProductionOrder", "productId", str(product.data.get("productId") or ""), limit=20
                ):
                    if production not in production_orders:
                        production_orders.append(production)
                    so_id = str(production.data.get("salesOrderId") or "")
                    if so_id:
                        sales_order = self._active(project_id, "SalesOrder", so_id)
                        if sales_order is not None and sales_order not in sales_orders:
                            sales_orders.append(sales_order)

        incidents = self._by_property(
            project_id, "SupplyRiskIncident", "purchaseOrderId", purchase_order_key
        )
        incident = next(
            (item for item in incidents if str(item.data.get("status") or "") in _ACTIVE_STATES),
            None,
        )

        scorecard: dict[str, Any] | None = None
        if supplier_id:
            try:
                result = QueryService(self.session, timeout_ms=60_000).run(
                    project_id,
                    "GetSupplierQualityScorecard",
                    {"supplierId": supplier_id},
                    principal,
                    limit=1,
                )
                rows = result.result if isinstance(result.result, list) else [result.result]
                scorecard = dict(rows[0]) if rows and isinstance(rows[0], dict) else None
            except Exception:
                scorecard = None

        timeline: list[dict[str, Any]] = []
        try:
            page = EventService(self.session).timeline(
                project_id, "PurchaseOrder", order.primary_key, principal, limit=30
            )
            timeline = [
                item.to_dict() if hasattr(item, "to_dict") else dict(item)
                for item in (page.get("events") or [])
            ]
        except Exception:
            timeline = []

        object_ids = {
            str(record.id)
            for record in (order, supplier, incident)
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
            input_data = execution.input or {}
            if target_id not in object_ids and str(input_data.get("incidentId") or "") != (
                incident.primary_key if incident else None
            ):
                continue
            actions.append(
                {
                    "id": str(execution.id),
                    "actionType": execution.action_type,
                    "status": execution.status,
                    "createdAt": execution.created_at.isoformat(),
                    "result": execution.result,
                }
            )

        audits = [
            {
                "id": str(row.id),
                "eventType": row.event_type,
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

        delay_days = self._delay_days(order.data.get("expectedDate"))
        response_done = any(
            item["actionType"] in _RESPONSE_ACTIONS and item["status"] == "succeeded"
            for item in actions
        )
        detected = (
            delay_days > 0
            or bool(incident and numberish(incident.data.get("delayedDays")) > 0)
            or any(item["actionType"] == "OpenSupplyRiskIncident" for item in actions)
        )
        checklist = [
            {"step": "detect", "label": "延迟风险识别", "done": detected},
            {"step": "open", "label": "风险立案", "done": incident is not None},
            {"step": "evidence", "label": "供应商记分卡证据", "done": scorecard is not None},
            {"step": "response", "label": "受治理响应（加急/换源）", "done": response_done},
            {
                "step": "close",
                "label": "风险关闭",
                "done": incident is not None and str(incident.data.get("status")) == "closed",
            },
        ]
        return {
            "purchaseOrder": self._view(order),
            "supplier": self._view(supplier),
            "lines": [self._view(row) for row in lines],
            "materials": [self._view(row) for row in materials],
            "inventory": [self._view(row) for row in inventory[:20]],
            "products": [self._view(row) for row in products[:20]],
            "productionOrders": [self._view(row) for row in production_orders[:20]],
            "salesOrders": [self._view(row) for row in sales_orders[:20]],
            "scorecard": scorecard,
            "incident": self._view(incident),
            "delayDays": delay_days,
            "timeline": timeline,
            "actions": actions,
            "audits": audits,
            "checklist": checklist,
            "closurePct": round(
                100 * sum(1 for item in checklist if item["done"]) / len(checklist)
            ),
        }
