"""Read-only multi-source object views with source-priority field survivorship."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, MEMBER_ROLES, OntologyVersionStatus
from odp_core.ontology import mask_cell_data, masked_properties, object_allowed
from odp_db.models import ObjectRecord, OntologyVersion, Project
from odp_db.object_service import ObjectFilter, ObjectService
from odp_db.ontology_service import ProjectNotFound


class MultiSourceViewNotFound(ValueError):
    code = "MULTI_SOURCE_VIEW_NOT_FOUND"
    status_code = 404

    def __init__(self, name: str) -> None:
        super().__init__(f"multi-source view not found: {name}")


class MultiSourceViewService:
    """Merge records from several source object types into one logical view."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_views(self, project_id: uuid.UUID, principal: Principal) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        version = self._published(project_id)
        spec = (version.schema_json.get("spec") if version is not None else {}) or {}
        return [
            dict(item)
            for item in spec.get("multiSourceViews") or []
            if isinstance(item, dict)
        ]

    def records(
        self,
        project_id: uuid.UUID,
        name: str,
        principal: Principal,
        *,
        limit: int = 50,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self.session.get(Project, project_id)
        if project is None:
            raise ProjectNotFound(project_id)
        rule = next(
            (item for item in self.list_views(project_id, principal) if item.get("apiName") == name),
            None,
        )
        if rule is None:
            raise MultiSourceViewNotFound(name)

        sources = sorted(
            [item for item in rule.get("sources") or [] if isinstance(item, dict)],
            key=lambda item: int(item.get("priority") or 0),
        )
        match_keys = [str(key) for key in rule.get("matchKeys") or []]
        groups: dict[tuple[str, ...], list[tuple[dict[str, Any], dict[str, Any], ObjectRecord]]] = defaultdict(list)
        for source in sources:
            object_type = source.get("objectType")
            if not isinstance(object_type, str):
                continue
            config = self._object_config(project_id, object_type)
            if not object_allowed(principal, config):
                continue
            hidden = masked_properties(principal, config)
            rows = self.session.scalars(
                select(ObjectRecord).where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.object_type == object_type,
                    ObjectRecord.deleted_at.is_(None),
                )
            ).all()
            source_property = source.get("sourceProperty")
            for record in rows:
                signature = (
                    tuple(str(record.data.get(key) or "") for key in match_keys)
                    if match_keys
                    else (object_type, record.primary_key)
                )
                visible_data, hidden_cells = mask_cell_data(record.data, principal)
                data = {
                    key: value
                    for key, value in visible_data.items()
                    if key not in hidden and key not in hidden_cells
                }
                if isinstance(source_property, str):
                    data[source_property] = object_type
                groups[signature].append((source, data, record))

        items: list[dict[str, Any]] = []
        for signature, members in sorted(groups.items()):
            if len({item[2].object_type for item in members}) < 2:
                continue
            merged: dict[str, Any] = {}
            for _source, data, _record in members:
                for key, value in data.items():
                    if key not in merged and value not in (None, ""):
                        merged[key] = value
            items.append(
                {
                    "signature": dict(zip(match_keys or ["primaryKey"], signature, strict=False)),
                    "source": members[0][1].get(
                        str(members[0][0].get("sourceProperty") or "sourceSystem"),
                        members[0][2].object_type,
                    ),
                    "sources": [record.object_type for _s, _d, record in members],
                    "data": merged,
                }
            )
            if len(items) >= limit:
                break
        return {"apiName": name, "objectType": rule.get("objectType"), "items": items}

    def write_back(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        """Materialize merged golden records into the logical object type.

        Uses the normal object write path so revision checks, validation,
        audit, idempotency and semantic-index enqueueing all apply. Requires
        owner/admin because this writes production objects.
        """

        require_role(principal, MANAGER_ROLES)
        report = self.records(project_id, name, principal, limit=200)
        rule = next(
            (
                item
                for item in self.list_views(project_id, principal)
                if item.get("apiName") == name
            ),
            None,
        )
        if rule is None:
            raise MultiSourceViewNotFound(name)
        object_type = str(rule.get("objectType"))
        target_config = self._object_config(project_id, object_type)
        allowed_fields = {
            str(item["apiName"])
            for item in target_config.get("properties") or []
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        }
        objects = ObjectService(self.session)
        created = 0
        updated = 0
        skipped = 0
        errors: list[str] = []
        for item in report["items"]:
            signature = str(item.get("signature") or "")
            data = {
                key: value
                for key, value in (item.get("data") or {}).items()
                if key in allowed_fields
            }
            if not data:
                skipped += 1
                continue
            key = f"multi-source:{name}:{signature}"
            existing = self._find_target(project_id, object_type, rule, item, principal)
            try:
                if existing is None:
                    objects.create_object(
                        project_id,
                        object_type,
                        data,
                        principal,
                        idempotency_key=f"{key}:create",
                    )
                    created += 1
                else:
                    primary_key_field = str(target_config.get("primaryKey") or "")
                    data.pop(primary_key_field, None)
                    current = objects.get_object(project_id, object_type, existing, principal)
                    objects.update_object(
                        project_id,
                        object_type,
                        existing,
                        data,
                        current.revision,
                        principal,
                        idempotency_key=f"{key}:update",
                    )
                    updated += 1
            except Exception as exc:
                self.session.rollback()
                skipped += 1
                errors.append(str(exc)[:400])
        return {
            "apiName": name,
            "objectType": object_type,
            "created": created,
            "updated": updated,
            "skipped": skipped,
            "errors": errors,
        }

    def _find_target(
        self,
        project_id: uuid.UUID,
        object_type: str,
        rule: dict[str, Any],
        item: dict[str, Any],
        principal: Principal,
    ) -> str | None:
        match_keys = [str(key) for key in rule.get("matchKeys") or []]
        signature = item.get("signature") or {}
        filters = [
            ObjectFilter(key, "eq", str(signature[key]))
            for key in match_keys
            if signature.get(key) not in (None, "")
        ]
        if not filters:
            return None
        page = ObjectService(self.session).list_objects(
            project_id, object_type, principal, filters=filters, limit=1
        )
        return page.items[0].primary_key if page.items else None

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

    def _object_config(self, project_id: uuid.UUID, object_type: str) -> dict[str, Any]:
        version = self._published(project_id)
        if version is None:
            return {}
        items = (version.schema_json.get("spec") or {}).get("objectTypes") or []
        for item in items:
            if isinstance(item, dict) and item.get("apiName") == object_type:
                return item
        return {}
