"""Structural diff for ontology packs.

Resources are matched by ``apiName``. Nested lists that use ``apiName`` or
``name`` as their identity (object properties and action parameters) are also
matched by identity instead of array index, so reordering alone is not reported.
Top-level pack metadata and spec projections are outside this diff.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ChangeType(StrEnum):
    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


class ResourceCollection(StrEnum):
    OBJECT_TYPES = "objectTypes"
    LINK_TYPES = "linkTypes"
    ACTION_TYPES = "actionTypes"
    SHARED_PROPERTY_TYPES = "sharedPropertyTypes"
    ENTITY_RESOLUTIONS = "entityResolutions"
    QUALITY_RULES = "qualityRules"
    OBJECT_POLICIES = "objectPolicies"
    AUTOMATIONS = "automations"
    OBJECT_VIEWS = "objectViews"
    FUNCTIONS = "functions"
    VALUE_TYPES = "valueTypes"
    TYPE_GROUPS = "typeGroups"
    INTERFACES = "interfaces"
    QUERY_TYPES = "queryTypes"


RESOURCE_KIND: dict[ResourceCollection, str] = {
    ResourceCollection.OBJECT_TYPES: "ObjectType",
    ResourceCollection.LINK_TYPES: "LinkType",
    ResourceCollection.ACTION_TYPES: "ActionType",
    ResourceCollection.SHARED_PROPERTY_TYPES: "SharedPropertyType",
    ResourceCollection.ENTITY_RESOLUTIONS: "EntityResolution",
    ResourceCollection.QUALITY_RULES: "QualityRule",
    ResourceCollection.OBJECT_POLICIES: "ObjectPolicy",
    ResourceCollection.AUTOMATIONS: "Automation",
    ResourceCollection.OBJECT_VIEWS: "ObjectView",
    ResourceCollection.FUNCTIONS: "Function",
    ResourceCollection.VALUE_TYPES: "ValueType",
    ResourceCollection.TYPE_GROUPS: "TypeGroup",
    ResourceCollection.INTERFACES: "Interface",
    ResourceCollection.QUERY_TYPES: "QueryType",
}

COLLECTION_ORDER: tuple[ResourceCollection, ...] = (
    ResourceCollection.OBJECT_TYPES,
    ResourceCollection.LINK_TYPES,
    ResourceCollection.ACTION_TYPES,
    ResourceCollection.SHARED_PROPERTY_TYPES,
    ResourceCollection.ENTITY_RESOLUTIONS,
    ResourceCollection.QUALITY_RULES,
    ResourceCollection.OBJECT_POLICIES,
    ResourceCollection.AUTOMATIONS,
    ResourceCollection.OBJECT_VIEWS,
    ResourceCollection.FUNCTIONS,
    ResourceCollection.VALUE_TYPES,
    ResourceCollection.TYPE_GROUPS,
    ResourceCollection.INTERFACES,
    ResourceCollection.QUERY_TYPES,
)


@dataclass(frozen=True, slots=True)
class FieldChange:
    """A leaf or collection-level change inside one resource."""

    path: str
    change_type: ChangeType
    before: Any = None
    after: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "changeType": self.change_type.value,
            "before": self.before,
            "after": self.after,
        }


@dataclass(frozen=True, slots=True)
class ResourceDiff:
    """One added, removed, or changed ontology resource."""

    collection: ResourceCollection
    api_name: str
    change_type: ChangeType
    changes: tuple[FieldChange, ...] = ()
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None

    @property
    def kind(self) -> str:
        return RESOURCE_KIND[self.collection]

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "kind": self.kind,
            "apiName": self.api_name,
            "changeType": self.change_type.value,
            "changes": [change.to_dict() for change in self.changes],
        }
        if self.before is not None:
            payload["before"] = self.before
        if self.after is not None:
            payload["after"] = self.after
        return payload


@dataclass(frozen=True, slots=True)
class OntologyDiff:
    """Complete diff between two ontology packs."""

    resources: tuple[ResourceDiff, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.resources

    @property
    def summary(self) -> dict[str, int]:
        counts = {change_type.value: 0 for change_type in ChangeType}
        for resource in self.resources:
            counts[resource.change_type.value] += 1
        counts["total"] = len(self.resources)
        return counts

    def for_collection(self, collection: ResourceCollection) -> tuple[ResourceDiff, ...]:
        return tuple(item for item in self.resources if item.collection is collection)

    def to_dict(self) -> dict[str, Any]:
        groups: dict[str, dict[str, list[dict[str, Any]]]] = {
            collection.value: {change_type.value: [] for change_type in ChangeType}
            for collection in COLLECTION_ORDER
        }
        for resource in self.resources:
            groups[resource.collection.value][resource.change_type.value].append(resource.to_dict())
        return {"summary": self.summary, **groups}

    def __bool__(self) -> bool:
        return not self.is_empty


def _list_identity_key(items: list[Any]) -> str | None:
    if not items:
        return None
    if not all(isinstance(item, dict) for item in items):
        return None
    if all(isinstance(item.get("apiName"), str) for item in items):
        return "apiName"
    if all(isinstance(item.get("name"), str) for item in items):
        return "name"
    return None


def _map_by_identity(items: list[Any], key: str) -> dict[str, dict[str, Any]]:
    mapped: dict[str, dict[str, Any]] = {}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get(key), str):
            mapped[item[key]] = item
    return mapped


def _diff_value(before: Any, after: Any, path: str, changes: list[FieldChange]) -> None:
    if before == after and type(before) is type(after):
        return

    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            child_path = f"{path}.{key}" if path else str(key)
            if key not in before:
                changes.append(
                    FieldChange(
                        path=child_path,
                        change_type=ChangeType.ADDED,
                        after=after[key],
                    )
                )
            elif key not in after:
                changes.append(
                    FieldChange(
                        path=child_path,
                        change_type=ChangeType.REMOVED,
                        before=before[key],
                    )
                )
            else:
                _diff_value(before[key], after[key], child_path, changes)
        return

    if isinstance(before, list) and isinstance(after, list):
        before_key = _list_identity_key(before)
        after_key = _list_identity_key(after)
        if not before:
            key = after_key
        elif not after:
            key = before_key
        else:
            key = before_key if before_key == after_key else None
        if key is not None:
            before_map = _map_by_identity(before, key)
            after_map = _map_by_identity(after, key)
            for item_key in sorted(set(before_map) | set(after_map)):
                child_path = f"{path}.{item_key}" if path else item_key
                if item_key not in before_map:
                    changes.append(
                        FieldChange(
                            path=child_path,
                            change_type=ChangeType.ADDED,
                            after=after_map[item_key],
                        )
                    )
                elif item_key not in after_map:
                    changes.append(
                        FieldChange(
                            path=child_path,
                            change_type=ChangeType.REMOVED,
                            before=before_map[item_key],
                        )
                    )
                else:
                    _diff_value(
                        before_map[item_key],
                        after_map[item_key],
                        child_path,
                        changes,
                    )
            return

    changes.append(
        FieldChange(
            path=path,
            change_type=ChangeType.CHANGED,
            before=before,
            after=after,
        )
    )


def _resources(pack: Any, collection: ResourceCollection) -> list[dict[str, Any]]:
    if not isinstance(pack, dict):
        return []
    spec = pack.get("spec")
    if not isinstance(spec, dict):
        return []
    items = spec.get(collection.value)
    if not isinstance(items, list):
        return []
    return [
        item for item in items if isinstance(item, dict) and isinstance(item.get("apiName"), str)
    ]


def diff_packs(before: dict[str, Any], after: dict[str, Any]) -> OntologyDiff:
    """Compute an ontology diff from ``before`` to ``after``."""

    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("ontology diff requires two pack objects")

    resources: list[ResourceDiff] = []
    for collection in COLLECTION_ORDER:
        before_map = {item["apiName"]: item for item in _resources(before, collection)}
        after_map = {item["apiName"]: item for item in _resources(after, collection)}

        for api_name in sorted(set(before_map) | set(after_map)):
            before_item = before_map.get(api_name)
            after_item = after_map.get(api_name)
            if before_item is None:
                resources.append(
                    ResourceDiff(
                        collection=collection,
                        api_name=api_name,
                        change_type=ChangeType.ADDED,
                        after=after_item,
                    )
                )
                continue
            if after_item is None:
                resources.append(
                    ResourceDiff(
                        collection=collection,
                        api_name=api_name,
                        change_type=ChangeType.REMOVED,
                        before=before_item,
                    )
                )
                continue

            changes: list[FieldChange] = []
            _diff_value(before_item, after_item, "", changes)
            if changes:
                resources.append(
                    ResourceDiff(
                        collection=collection,
                        api_name=api_name,
                        change_type=ChangeType.CHANGED,
                        changes=tuple(changes),
                    )
                )

    return OntologyDiff(resources=tuple(resources))
