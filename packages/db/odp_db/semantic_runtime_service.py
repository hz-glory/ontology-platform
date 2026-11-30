"""Runtime reads for interfaces and type groups from the published ontology."""

from __future__ import annotations

import copy
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.models import InterfaceIndex, ObjectTypeIndex, OntologyVersion
from odp_db.ontology_service import OntologyService


class SemanticRuntimeService:
    """Expose semantic contracts (interfaces, type groups) to applications."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self._ontology = OntologyService(session)

    def _published(self, project_id: uuid.UUID, principal: Principal) -> OntologyVersion:
        require_role(principal, MEMBER_ROLES)
        version = self._ontology.get_published(project_id, principal)
        if version is None:
            from odp_db.ontology_service import OntologyNotPublished

            raise OntologyNotPublished(project_id)
        return version

    @staticmethod
    def _interface_view_from_config(api_name: str, config: dict[str, Any]) -> dict[str, Any]:
        properties = config.get("properties")
        return {
            "apiName": api_name,
            "displayName": config.get("displayName", api_name),
            "description": config.get("description"),
            "properties": copy.deepcopy(properties) if isinstance(properties, list) else [],
            "implementers": list(config.get("implementers") or []),
        }

    @staticmethod
    def _interface_view(row: InterfaceIndex) -> dict[str, Any]:
        return SemanticRuntimeService._interface_view_from_config(
            row.api_name, row.config_json
        )

    def _interface_views(self, version: OntologyVersion) -> list[dict[str, Any]]:
        rows = self.session.scalars(
            select(InterfaceIndex)
            .where(InterfaceIndex.version_id == version.id)
            .order_by(InterfaceIndex.api_name)
        ).all()
        if rows:
            return [self._interface_view(row) for row in rows]

        # Versions published before the interface index existed: derive the
        # same view directly from the immutable published pack.
        spec = version.schema_json.get("spec")
        items = spec.get("interfaces") if isinstance(spec, dict) else None
        object_types = spec.get("objectTypes") if isinstance(spec, dict) else None
        object_types = object_types if isinstance(object_types, list) else []
        views: list[dict[str, Any]] = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
                continue
            config = copy.deepcopy(item)
            config["implementers"] = sorted(
                str(obj["apiName"])
                for obj in object_types
                if isinstance(obj, dict)
                and item["apiName"] in (obj.get("interfaces") or [])
            )
            views.append(
                self._interface_view_from_config(str(item["apiName"]), config)
            )
        return views

    def list_interfaces(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, Any]]:
        return self._interface_views(self._published(project_id, principal))

    def get_interface(
        self, project_id: uuid.UUID, api_name: str, principal: Principal
    ) -> dict[str, Any]:
        for view in self._interface_views(self._published(project_id, principal)):
            if view["apiName"] == api_name:
                return view
        from odp_db.ontology_service import ObjectTypeNotFound

        raise ObjectTypeNotFound(api_name)

    def interface_object_types(
        self, project_id: uuid.UUID, api_name: str, principal: Principal
    ) -> list[dict[str, Any]]:
        interface = self.get_interface(project_id, api_name, principal)
        version = self._published(project_id, principal)
        rows = self.session.scalars(
            select(ObjectTypeIndex)
            .where(
                ObjectTypeIndex.version_id == version.id,
                ObjectTypeIndex.api_name.in_(interface["implementers"]),
            )
            .order_by(ObjectTypeIndex.api_name)
        ).all()
        result: list[dict[str, Any]] = []
        for row in rows:
            config = row.config_json
            result.append(
                {
                    "apiName": row.api_name,
                    "displayName": config.get("displayName", row.api_name),
                    "primaryKey": row.primary_key,
                    "titleKey": row.title_key,
                    "properties": [
                        {
                            "apiName": prop.get("apiName"),
                            "displayName": prop.get("displayName"),
                            "dataType": prop.get("dataType"),
                            "required": prop.get("required", False),
                        }
                        for prop in (config.get("properties") or [])
                        if isinstance(prop, dict) and prop.get("apiName") in {
                            item.get("apiName") for item in interface["properties"]
                        }
                    ],
                }
            )
        return result

    def _type_groups(self, project_id: uuid.UUID, principal: Principal) -> list[dict[str, Any]]:
        version = self._published(project_id, principal)
        spec = version.schema_json.get("spec")
        groups = spec.get("typeGroups") if isinstance(spec, dict) else None
        return [copy.deepcopy(item) for item in groups if isinstance(item, dict)] if isinstance(groups, list) else []

    def list_type_groups(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, Any]]:
        return self._type_groups(project_id, principal)

    def get_type_group(
        self, project_id: uuid.UUID, api_name: str, principal: Principal
    ) -> dict[str, Any]:
        for group in self._type_groups(project_id, principal):
            if group.get("apiName") == api_name:
                return group
        from odp_db.ontology_service import ObjectTypeNotFound

        raise ObjectTypeNotFound(api_name)
