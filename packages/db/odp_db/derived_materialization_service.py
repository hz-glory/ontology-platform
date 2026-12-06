"""Explicit refresh of materialized cross-link derived properties (R1 v2)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import BUILDER_ROLES, OntologyVersionStatus
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, ObjectRecord, OntologyVersion, Project
from odp_db.object_service import (
    ObjectService,
    apply_materialized_derived_properties,
    derived_property_map,
)
from odp_db.ontology_service import ProjectNotFound


class DerivedMaterializationNotFound(ValueError):
    code = "DERIVED_MATERIALIZATION_NOT_FOUND"
    status_code = 404

    def __init__(self, object_type: str, primary_key: str) -> None:
        super().__init__(f"object not found: {object_type}/{primary_key}")


class DerivedMaterializationService:
    """Recompute stored derived values after linked objects have changed."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def refresh_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        project = self.session.get(Project, project_id)
        if project is None:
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
        config = self._object_config(version, object_type) if version is not None else {}
        materialized = {
            name: item
            for name, item in derived_property_map(config).items()
            if item.get("materialized") is True
        }
        objects = ObjectService(self.session)
        view = objects.get_object(project_id, object_type, primary_key, principal)
        link_values: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for derived in materialized.values():
            aggregate = derived.get("aggregate")
            if not isinstance(aggregate, dict):
                continue
            link_type = aggregate.get("linkType")
            direction = aggregate.get("direction")
            if not isinstance(link_type, str) or direction not in ("outgoing", "incoming"):
                continue
            key = (link_type, direction)
            if key in link_values:
                continue
            page = objects.list_links(
                project_id,
                object_type,
                primary_key,
                link_type,
                principal,
                limit=200,
                direction=direction,
            )
            rows: list[dict[str, Any]] = []
            for link in page.links:
                if link.direction != direction:
                    continue
                try:
                    linked = objects.get_object(
                        project_id,
                        link.object.object_type,
                        link.object.primary_key,
                        principal,
                    )
                except Exception:
                    continue
                rows.append(linked.data)
            link_values[key] = rows

        data = dict(view.data)
        updated = apply_materialized_derived_properties(
            config, data, link_values=link_values
        )
        values = {name: updated.get(name) for name in materialized}
        record = self.session.get(ObjectRecord, view.id)
        if record is None:
            raise DerivedMaterializationNotFound(object_type, primary_key)
        before = dict(record.data)
        record.data = updated
        record.revision += 1
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="derived.materialized",
                resource_type="object",
                resource_id=str(record.id),
                event_metadata={
                    "objectType": object_type,
                    "primaryKey": primary_key,
                    "properties": sorted(values),
                    "before": {name: before.get(name) for name in values},
                    "after": values,
                },
            )
        )
        self.session.commit()
        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "revision": record.revision,
            "values": values,
        }

    @staticmethod
    def _object_config(version: OntologyVersion, object_type: str) -> dict[str, Any]:
        items = (version.schema_json.get("spec") or {}).get("objectTypes") or []
        for item in items:
            if isinstance(item, dict) and item.get("apiName") == object_type:
                return item
        return {}
