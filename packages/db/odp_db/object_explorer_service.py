"""Config-generated object explorer charts and set comparisons (R3 views)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, OntologyVersionStatus
from odp_db.models import OntologyVersion, Project
from odp_db.object_service import AggregateMetric, ObjectFilter, ObjectService
from odp_db.ontology_service import ProjectNotFound


class ExplorerPanelNotFound(ValueError):
    code = "EXPLORER_PANEL_NOT_FOUND"
    status_code = 404

    def __init__(self, name: str) -> None:
        super().__init__(f"explorer panel not found: {name}")


class ObjectExplorerService:
    """Read-only analytics panels declared by the FDE in the published pack."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_panels(self, project_id: uuid.UUID, principal: Principal) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        spec = self._spec(project_id)
        panels: list[dict[str, Any]] = []
        for item in spec.get("explorerCharts") or []:
            if isinstance(item, dict):
                panels.append({**item, "kind": item.get("kind") or "bar", "panelType": "chart"})
        for item in spec.get("explorerComparisons") or []:
            if isinstance(item, dict):
                panels.append({**item, "panelType": "comparison"})
        for item in spec.get("explorerPivots") or []:
            if isinstance(item, dict):
                panels.append({**item, "panelType": "pivot"})
        return panels

    def chart(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        chart = next(
            (
                item
                for item in self._spec(project_id).get("explorerCharts") or []
                if isinstance(item, dict) and item.get("apiName") == name
            ),
            None,
        )
        if chart is None:
            raise ExplorerPanelNotFound(name)
        raw_metric = chart.get("metric")
        metric_config = raw_metric if isinstance(raw_metric, dict) else {}
        function = str(metric_config.get("function") or "count")
        metric = AggregateMetric(function, metric_config.get("property"), alias="value")
        filters = [ObjectFilter.parse(chart["filter"])] if isinstance(chart.get("filter"), str) else []
        result = ObjectService(self.session).aggregate_objects(
            project_id,
            str(chart.get("objectType")),
            principal,
            filters=filters,
            group_by=[str(chart.get("groupBy"))],
            metrics=[metric],
            limit=int(chart.get("limit") or 20),
        )
        points = [
            {
                "label": row.group.get(str(chart.get("groupBy"))),
                "value": row.metrics.get("value"),
            }
            for row in result.rows
        ]
        return {
            "apiName": name,
            "displayName": chart.get("displayName"),
            "kind": chart.get("kind") or "bar",
            "groupBy": chart.get("groupBy"),
            "metric": metric.to_dict(),
            "points": points,
            "total": result.total,
        }

    def pivot(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        """Cross-tabulate one object type by two declared properties."""

        require_role(principal, MEMBER_ROLES)
        pivot = next(
            (
                item
                for item in self._spec(project_id).get("explorerPivots") or []
                if isinstance(item, dict) and item.get("apiName") == name
            ),
            None,
        )
        if pivot is None:
            raise ExplorerPanelNotFound(name)
        row_field = str(pivot.get("rows"))
        column_field = str(pivot.get("columns"))
        raw_metric = pivot.get("metric")
        metric_config = raw_metric if isinstance(raw_metric, dict) else {}
        function = str(metric_config.get("function") or "count")
        metric = AggregateMetric(function, metric_config.get("property"), alias="value")
        filters = [ObjectFilter.parse(pivot["filter"])] if isinstance(pivot.get("filter"), str) else []
        result = ObjectService(self.session).aggregate_objects(
            project_id,
            str(pivot.get("objectType")),
            principal,
            filters=filters,
            group_by=[row_field, column_field],
            metrics=[metric],
            limit=int(pivot.get("limit") or 20),
        )
        row_keys: list[str] = []
        column_keys: list[str] = []
        cells: dict[str, dict[str, Any]] = {}
        for row in result.rows:
            row_key = str(row.group.get(row_field) or "—")
            column_key = str(row.group.get(column_field) or "—")
            if row_key not in cells:
                cells[row_key] = {}
                row_keys.append(row_key)
            if column_key not in column_keys:
                column_keys.append(column_key)
            cells[row_key][column_key] = row.metrics.get("value")
        return {
            "apiName": name,
            "displayName": pivot.get("displayName"),
            "objectType": pivot.get("objectType"),
            "rows": row_field,
            "columns": column_field,
            "metric": metric.to_dict(),
            "rowKeys": row_keys,
            "columnKeys": column_keys,
            "cells": cells,
            "total": result.total,
        }

    def compare(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        comparison = next(
            (
                item
                for item in self._spec(project_id).get("explorerComparisons") or []
                if isinstance(item, dict) and item.get("apiName") == name
            ),
            None,
        )
        if comparison is None:
            raise ExplorerPanelNotFound(name)
        object_type = str(comparison.get("objectType"))
        fields = [str(item) for item in comparison.get("fields") or []]
        limit = int(comparison.get("limit") or 50)
        objects = ObjectService(self.session)
        left = self._by_key(
            objects.list_objects(
                project_id,
                object_type,
                principal,
                filters=(ObjectFilter.parse(str(comparison["left"])),),
                limit=limit,
            ).items
        )
        right = self._by_key(
            objects.list_objects(
                project_id,
                object_type,
                principal,
                filters=(ObjectFilter.parse(str(comparison["right"])),),
                limit=limit,
            ).items
        )
        items: list[dict[str, Any]] = []
        for key in sorted(set(left) | set(right)):
            before = left.get(key)
            after = right.get(key)
            if before is None:
                change = "added"
            elif after is None:
                change = "removed"
            else:
                changed = [field for field in fields if before.data.get(field) != after.data.get(field)]
                if not changed:
                    continue
                change = "changed"
            items.append(
                {
                    "primaryKey": key,
                    "change": change,
                    "before": {field: before.data.get(field) for field in fields} if before else None,
                    "after": {field: after.data.get(field) for field in fields} if after else None,
                }
            )
        return {
            "apiName": name,
            "displayName": comparison.get("displayName"),
            "objectType": object_type,
            "fields": fields,
            "items": items,
            "summary": {
                "added": sum(1 for item in items if item["change"] == "added"),
                "removed": sum(1 for item in items if item["change"] == "removed"),
                "changed": sum(1 for item in items if item["change"] == "changed"),
            },
        }

    @staticmethod
    def _by_key(items: Any) -> dict[str, Any]:
        return {item.primary_key: item for item in items}

    def _spec(self, project_id: uuid.UUID) -> dict[str, Any]:
        if self.session.get(Project, project_id) is None:
            raise ProjectNotFound(project_id)
        version = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        return (version.schema_json.get("spec") if version is not None else {}) or {}
