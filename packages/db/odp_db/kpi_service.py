"""Project KPI catalog and read-only computation over object data."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, OntologyVersionStatus, ProjectStatus
from odp_db.models import ObjectTypeIndex, OntologyVersion, Project
from odp_db.ontology_service import OntologyServiceError, ProjectNotFound

KpiDirection = Literal["higher", "lower"]


class KpiServiceError(OntologyServiceError):
    """Base error raised by the KPI service."""

    code = "KPI_ERROR"
    status_code = 400


class KpiNotFound(KpiServiceError):
    code = "KPI_NOT_FOUND"
    status_code = 404

    def __init__(self, api_name: str) -> None:
        super().__init__(
            "KPI not found",
            details=[{"apiName": api_name}],
        )


class KpiProjectArchived(KpiServiceError):
    code = "PROJECT_ARCHIVED"
    status_code = 409

    def __init__(self, project_id: uuid.UUID) -> None:
        super().__init__(
            "archived projects cannot read KPI views",
            details=[{"projectId": str(project_id)}],
        )


@dataclass(frozen=True, slots=True)
class KpiDefinition:
    api_name: str
    display_name: str
    description: str
    unit: str
    target: float | None
    direction: KpiDirection
    formula: str
    object_types: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class KpiValue:
    definition: KpiDefinition
    value: float | None
    numerator: float | None
    denominator: float | None
    sample_size: int
    available: bool
    reason: str | None = None
    breakdown: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        target = self.definition.target
        status = "unavailable"
        if self.available and self.value is None:
            status = "no_data"
        elif self.available and self.value is not None:
            if target is None:
                status = "no_target"
            elif self.definition.direction == "higher":
                status = "on_target" if self.value >= target else "off_target"
            else:
                status = "on_target" if self.value <= target else "off_target"

        return {
            "apiName": self.definition.api_name,
            "displayName": self.definition.display_name,
            "description": self.definition.description,
            "value": self.value,
            "unit": self.definition.unit,
            "target": target,
            "direction": self.definition.direction,
            "formula": self.definition.formula,
            "objectTypes": list(self.definition.object_types),
            "numerator": self.numerator,
            "denominator": self.denominator,
            "sampleSize": self.sample_size,
            "available": self.available,
            "reason": self.reason,
            "status": status,
            "breakdown": dict(self.breakdown),
        }


KPI_DEFINITIONS: tuple[KpiDefinition, ...] = (
    KpiDefinition(
        api_name="otif",
        display_name="订单按时交付率",
        description="以关闭时间不晚于承诺日期作为按时交付口径，覆盖未取消且设置承诺日期的销售订单。",
        unit="percent",
        target=0.95,
        direction="higher",
        formula="按时关闭的销售订单 / 未取消且有承诺日期的销售订单",
        object_types=("SalesOrder",),
    ),
    KpiDefinition(
        api_name="oee",
        display_name="设备综合效率（OEE）",
        description="基于工单计划/实际时长、非计划停机、产出数量与质检良品数计算的演示代理值。",
        unit="percent",
        target=0.75,
        direction="higher",
        formula="可用率 × 绩效 × 质量合格率",
        object_types=("WorkOrder", "DowntimeEvent", "ProductionReport"),
    ),
    KpiDefinition(
        api_name="defect_rate",
        display_name="质量缺陷率",
        description="质检发现的缺陷数占抽检样本数的比例，越低越好。",
        unit="percent",
        target=0.02,
        direction="lower",
        formula="缺陷数 / 抽检样本数",
        object_types=("QualityInspection",),
    ),
    KpiDefinition(
        api_name="inventory_availability",
        display_name="库存可用率",
        description="可用库存占在库库存的比例；库存周转需要成本口径，演示阶段暂以可用率代替。",
        unit="percent",
        target=0.8,
        direction="higher",
        formula="可用库存 / 在库库存",
        object_types=("InventoryBalance",),
    ),
    KpiDefinition(
        api_name="supplier_fill_rate",
        display_name="供应商订单满足率",
        description="采购订单行累计收货数量占订购数量的比例，衡量供应商按量交付情况。",
        unit="percent",
        target=0.95,
        direction="higher",
        formula="已收货数量 / 订购数量",
        object_types=("PurchaseOrderLine",),
    ),
)

_DEFINITIONS_BY_NAME = {definition.api_name: definition for definition in KPI_DEFINITIONS}

_OTIF_SQL = text(
    """
    SELECT
        count(*) FILTER (
            WHERE data->>'status' = 'closed'
              AND nullif(data->>'updatedAt', '')::timestamptz
                  < (nullif(data->>'requestedDate', '')::date + interval '1 day')
        ) AS numerator,
        count(*) AS denominator,
        count(*) AS sample_size
    FROM objects
    WHERE project_id = :project_id
      AND object_type = 'SalesOrder'
      AND deleted_at IS NULL
      AND data->>'status' <> 'cancelled'
      AND nullif(data->>'requestedDate', '') IS NOT NULL
    """
)

_OEE_SQL = text(
    """
    WITH wo AS (
        SELECT data FROM objects
        WHERE project_id = :project_id
          AND object_type = 'WorkOrder'
          AND deleted_at IS NULL
          AND data->>'status' <> 'cancelled'
    ),
    report AS (
        SELECT data FROM objects
        WHERE project_id = :project_id
          AND object_type = 'ProductionReport'
          AND deleted_at IS NULL
    ),
    downtime AS (
        SELECT data FROM objects
        WHERE project_id = :project_id
          AND object_type = 'DowntimeEvent'
          AND deleted_at IS NULL
          AND data->>'category' = 'unplanned'
    )
    SELECT
        coalesce((
            SELECT sum(greatest(extract(epoch from (
                coalesce(
                    nullif(data->>'actualEnd', '')::timestamptz,
                    nullif(data->>'plannedEnd', '')::timestamptz
                )
                - coalesce(
                    nullif(data->>'actualStart', '')::timestamptz,
                    nullif(data->>'plannedStart', '')::timestamptz
                )
            )) / 60.0, 0))
            FROM wo
        ), 0) AS run_minutes,
        coalesce((
            SELECT sum(coalesce(nullif(data->>'durationMinutes', '')::numeric, 0))
            FROM downtime
        ), 0) AS downtime_minutes,
        coalesce((
            SELECT sum(
                coalesce(nullif(data->>'completedQuantity', '')::numeric, 0)
                + coalesce(nullif(data->>'scrapQuantity', '')::numeric, 0)
            )
            FROM wo
        ), 0) AS produced_quantity,
        coalesce((
            SELECT sum(coalesce(nullif(data->>'plannedQuantity', '')::numeric, 0))
            FROM wo
        ), 0) AS planned_quantity,
        coalesce((
            SELECT sum(coalesce(nullif(data->>'goodQuantity', '')::numeric, 0))
            FROM report
        ), 0) AS good_quantity,
        coalesce((
            SELECT sum(
                coalesce(nullif(data->>'goodQuantity', '')::numeric, 0)
                + coalesce(nullif(data->>'scrapQuantity', '')::numeric, 0)
            )
            FROM report
        ), 0) AS total_quantity,
        (SELECT count(*) FROM wo) AS sample_size
    """
)

_DEFECT_RATE_SQL = text(
    """
    SELECT
        coalesce(sum(coalesce(nullif(data->>'defectCount', '')::numeric, 0)), 0) AS numerator,
        coalesce(sum(coalesce(nullif(data->>'sampleSize', '')::numeric, 0)), 0) AS denominator,
        count(*) AS sample_size
    FROM objects
    WHERE project_id = :project_id
      AND object_type = 'QualityInspection'
      AND deleted_at IS NULL
    """
)

_INVENTORY_AVAILABILITY_SQL = text(
    """
    SELECT
        coalesce(sum(coalesce(nullif(data->>'availableQuantity', '')::numeric, 0)), 0) AS numerator,
        coalesce(sum(coalesce(nullif(data->>'onHandQuantity', '')::numeric, 0)), 0) AS denominator,
        count(*) AS sample_size
    FROM objects
    WHERE project_id = :project_id
      AND object_type = 'InventoryBalance'
      AND deleted_at IS NULL
    """
)

_SUPPLIER_FILL_RATE_SQL = text(
    """
    SELECT
        coalesce(sum(coalesce(nullif(data->>'receivedQuantity', '')::numeric, 0)), 0) AS numerator,
        coalesce(sum(coalesce(nullif(data->>'quantity', '')::numeric, 0)), 0) AS denominator,
        count(*) AS sample_size
    FROM objects
    WHERE project_id = :project_id
      AND object_type = 'PurchaseOrderLine'
      AND deleted_at IS NULL
    """
)


class KpiService:
    """Compute the built-in manufacturing KPI catalog for a project."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_kpis(self, project_id: uuid.UUID, principal: Principal) -> tuple[KpiValue, ...]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        available_types = self._published_object_types(project)
        return tuple(
            self._compute(project.id, definition, available_types)
            for definition in KPI_DEFINITIONS
        )

    def get_kpi(
        self,
        project_id: uuid.UUID,
        api_name: str,
        principal: Principal,
    ) -> KpiValue:
        definition = _DEFINITIONS_BY_NAME.get(api_name)
        if definition is None:
            raise KpiNotFound(api_name)
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        available_types = self._published_object_types(project)
        return self._compute(project.id, definition, available_types)

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        if project.status != ProjectStatus.ACTIVE.value:
            raise KpiProjectArchived(project_id)
        return project

    def _published_object_types(self, project: Project) -> set[str] | None:
        version = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        if version is None:
            return None
        return set(
            self.session.scalars(
                select(ObjectTypeIndex.api_name).where(
                    ObjectTypeIndex.version_id == version.id
                )
            )
        )

    def _compute(
        self,
        project_id: uuid.UUID,
        definition: KpiDefinition,
        available_types: set[str] | None,
    ) -> KpiValue:
        if available_types is None:
            return self._unavailable(definition, "ontology is not published")
        missing = [
            object_type
            for object_type in definition.object_types
            if object_type not in available_types
        ]
        if missing:
            return self._unavailable(
                definition,
                f"missing object types: {', '.join(missing)}",
            )

        if definition.api_name == "oee":
            return self._compute_oee(project_id, definition)
        if definition.api_name == "defect_rate":
            return self._ratio_from_sql(
                project_id,
                definition,
                _DEFECT_RATE_SQL,
            )
        if definition.api_name == "inventory_availability":
            return self._ratio_from_sql(
                project_id,
                definition,
                _INVENTORY_AVAILABILITY_SQL,
            )
        if definition.api_name == "supplier_fill_rate":
            return self._ratio_from_sql(
                project_id,
                definition,
                _SUPPLIER_FILL_RATE_SQL,
            )
        return self._ratio_from_sql(project_id, definition, _OTIF_SQL)

    def _ratio_from_sql(
        self,
        project_id: uuid.UUID,
        definition: KpiDefinition,
        statement: Any,
    ) -> KpiValue:
        row = self.session.execute(statement, {"project_id": project_id}).one()
        numerator = float(row._mapping["numerator"] or 0)
        denominator = float(row._mapping["denominator"] or 0)
        sample_size = int(row._mapping["sample_size"] or 0)
        if denominator <= 0:
            return self._no_data(definition, sample_size)
        return KpiValue(
            definition=definition,
            value=round(numerator / denominator, 6),
            numerator=numerator,
            denominator=denominator,
            sample_size=sample_size,
            available=True,
        )

    def _compute_oee(
        self,
        project_id: uuid.UUID,
        definition: KpiDefinition,
    ) -> KpiValue:
        row = self.session.execute(_OEE_SQL, {"project_id": project_id}).one()
        mapping = row._mapping
        run_minutes = float(mapping["run_minutes"] or 0)
        downtime_minutes = float(mapping["downtime_minutes"] or 0)
        produced_quantity = float(mapping["produced_quantity"] or 0)
        planned_quantity = float(mapping["planned_quantity"] or 0)
        good_quantity = float(mapping["good_quantity"] or 0)
        total_quantity = float(mapping["total_quantity"] or 0)

        availability = (
            min(1.0, max(0.0, 1.0 - downtime_minutes / run_minutes))
            if run_minutes > 0
            else None
        )
        performance = (
            min(1.0, produced_quantity / planned_quantity)
            if planned_quantity > 0
            else None
        )
        quality = good_quantity / total_quantity if total_quantity > 0 else None
        sample_size = int(mapping.get("sample_size", 0) or 0)

        if availability is None or performance is None or quality is None:
            return self._no_data(definition, sample_size)

        value = availability * performance * quality
        return KpiValue(
            definition=definition,
            value=round(value, 6),
            numerator=round(value, 6),
            denominator=1.0,
            sample_size=sample_size,
            available=True,
            breakdown={
                "availability": round(availability, 6),
                "performance": round(performance, 6),
                "quality": round(quality, 6),
            },
        )

    @staticmethod
    def _unavailable(definition: KpiDefinition, reason: str) -> KpiValue:
        return KpiValue(
            definition=definition,
            value=None,
            numerator=None,
            denominator=None,
            sample_size=0,
            available=False,
            reason=reason,
        )

    @staticmethod
    def _no_data(definition: KpiDefinition, sample_size: int) -> KpiValue:
        return KpiValue(
            definition=definition,
            value=None,
            numerator=None,
            denominator=None,
            sample_size=sample_size,
            available=True,
            reason="no data",
        )
