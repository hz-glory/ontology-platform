"""Cross-type search across published schema and object instances (P1-4a)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService


@dataclass(frozen=True, slots=True)
class SearchHit:
    kind: str
    id: str
    title: str
    subtitle: str | None
    object_type: str | None = None
    primary_key: str | None = None
    api_name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "id": self.id,
            "title": self.title,
            "subtitle": self.subtitle,
            "objectType": self.object_type,
            "primaryKey": self.primary_key,
            "apiName": self.api_name,
        }


@dataclass(frozen=True, slots=True)
class SearchResult:
    query: str
    objects: tuple[SearchHit, ...] = ()
    object_types: tuple[SearchHit, ...] = ()
    action_types: tuple[SearchHit, ...] = ()
    link_types: tuple[SearchHit, ...] = ()

    @property
    def total(self) -> int:
        return len(self.objects) + len(self.object_types) + len(self.action_types) + len(self.link_types)

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "objects": [hit.to_dict() for hit in self.objects],
            "objectTypes": [hit.to_dict() for hit in self.object_types],
            "actionTypes": [hit.to_dict() for hit in self.action_types],
            "linkTypes": [hit.to_dict() for hit in self.link_types],
            "total": self.total,
        }


def _label(config: Any, api_name: str) -> str:
    if isinstance(config, dict):
        for key in ("displayName", "pluralDisplayName", "name"):
            value = config.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return api_name


def _description(config: Any) -> str | None:
    if isinstance(config, dict):
        value = config.get("description")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _matches(query: str, *values: Any) -> bool:
    return any(isinstance(value, str) and query in value.casefold() for value in values)


class SearchService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def search(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        query: str,
        *,
        limit: int = 50,
    ) -> SearchResult:
        cleaned = (query or "").strip()
        if not cleaned:
            return SearchResult(query="")
        needle = cleaned.casefold()
        ontology = OntologyService(self.session)
        objects = ObjectService(self.session)

        type_hits: list[SearchHit] = []
        for row in ontology.list_object_types(project_id, principal):
            config = row.config_json
            if _matches(needle, row.api_name, _label(config, row.api_name), _description(config)):
                type_hits.append(
                    SearchHit(
                        kind="object_type",
                        id=row.api_name,
                        title=_label(config, row.api_name),
                        subtitle=row.api_name,
                        api_name=row.api_name,
                    )
                )

        action_hits: list[SearchHit] = []
        for action_row in ontology.list_action_types(project_id, principal):
            config = action_row.config_json
            if _matches(needle, action_row.api_name, _label(config, action_row.api_name), _description(config)):
                action_hits.append(
                    SearchHit(
                        kind="action_type",
                        id=action_row.api_name,
                        title=_label(config, action_row.api_name),
                        subtitle=action_row.api_name,
                        api_name=action_row.api_name,
                    )
                )

        link_hits: list[SearchHit] = []
        for link_row in ontology.list_link_types(project_id, principal):
            config = link_row.config_json
            if _matches(needle, link_row.api_name, _label(config, link_row.api_name), _description(config)):
                link_hits.append(
                    SearchHit(
                        kind="link_type",
                        id=link_row.api_name,
                        title=_label(config, link_row.api_name),
                        subtitle=link_row.api_name,
                        api_name=link_row.api_name,
                    )
                )

        instance_hits: list[SearchHit] = []
        per_type_limit = max(5, min(limit, 20))
        for type_row in ontology.list_object_types(project_id, principal):
            page = objects.list_objects(
                project_id,
                type_row.api_name,
                principal,
                query=cleaned,
                limit=per_type_limit,
            )
            for item in page.items:
                data = item.to_dict()
                instance_hits.append(
                    SearchHit(
                        kind="object",
                        id=str(data.get("id") or ""),
                        title=str(data.get("title") or data.get("primaryKey") or ""),
                        subtitle=f"{item.object_type} · {item.primary_key}",
                        object_type=item.object_type,
                        primary_key=item.primary_key,
                    )
                )
            if len(instance_hits) >= limit:
                break

        return SearchResult(
            query=cleaned,
            objects=tuple(instance_hits[:limit]),
            object_types=tuple(type_hits[:limit]),
            action_types=tuple(action_hits[:limit]),
            link_types=tuple(link_hits[:limit]),
        )
