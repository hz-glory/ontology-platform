"""Publish-time compatibility checks that need instance counts.

The ontology kernel validates a pack in isolation. This module adds the
project-specific checks that can only run when the current project data is
available: destructive schema changes against live object instances and link
instances, plus action references that would become dangling.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from odp_core.ontology import (
    ChangeType,
    ResourceCollection,
    ResourceDiff,
    Severity,
    ValidationIssue,
    ValidationResult,
    ValidationStage,
    diff_packs,
)


@dataclass(frozen=True, slots=True)
class InstanceInventory:
    """Instance counts for one project, keyed by object/link type api name."""

    objects: Mapping[str, int] = field(default_factory=dict)
    links: Mapping[str, int] = field(default_factory=dict)

    def object_count(self, object_type: str) -> int:
        return int(self.objects.get(object_type, 0))

    def link_count(self, link_type: str) -> int:
        return int(self.links.get(link_type, 0))


def _issue(
    code: str,
    message: str,
    *,
    path: str,
    suggestion: str,
) -> ValidationIssue:
    return ValidationIssue(
        code=code,
        message=message,
        path=path,
        severity=Severity.ERROR,
        stage=ValidationStage.DATA_COMPATIBILITY,
        suggestion=suggestion,
    )


def _plural(count: int, singular: str) -> str:
    return f"{count} {singular}{'' if count == 1 else 's'}"


def _has_non_null_default(property_def: Any) -> bool:
    return isinstance(property_def, dict) and property_def.get("default") is not None


def _property_path(object_type: str, property_name: str, suffix: str = "") -> str:
    path = f"ObjectType.{object_type}.properties.{property_name}"
    return f"{path}.{suffix}" if suffix else path


def _object_type_issues(
    resource: ResourceDiff,
    count: int,
    after_object_types: Mapping[str, Any],
) -> list[ValidationIssue]:
    object_type = resource.api_name
    if count <= 0:
        return []

    if resource.change_type is ChangeType.REMOVED:
        return [
            _issue(
                "OBJECT_TYPE_HAS_INSTANCES",
                f"{object_type}: cannot remove object type because {_plural(count, 'object instance')} exist",
                path=f"ObjectType.{object_type}",
                suggestion="Archive or migrate all object instances before removing the type.",
            )
        ]

    issues: list[ValidationIssue] = []
    for change in resource.changes:
        parts = change.path.split(".")
        if change.path == "primaryKey" and change.change_type in (
            ChangeType.CHANGED,
            ChangeType.ADDED,
            ChangeType.REMOVED,
        ):
            issues.append(
                _issue(
                    "PRIMARY_KEY_CHANGE_WITH_INSTANCES",
                    f"{object_type}: cannot change primaryKey from "
                    f"{change.before!r} to {change.after!r} because "
                    f"{_plural(count, 'object instance')} exist",
                    path=f"ObjectType.{object_type}.primaryKey",
                    suggestion="Archive or migrate all object instances before changing the primary key.",
                )
            )
            continue

        if len(parts) < 2 or parts[0] != "properties":
            continue
        property_name = parts[1]

        if len(parts) == 2 and change.change_type is ChangeType.REMOVED:
            issues.append(
                _issue(
                    "PROPERTY_REMOVED_WITH_INSTANCES",
                    f"{object_type}.{property_name}: cannot remove property because "
                    f"{_plural(count, 'object instance')} exist",
                    path=_property_path(object_type, property_name),
                    suggestion="Archive or migrate all object instances before removing the property.",
                )
            )
            continue

        if len(parts) >= 3 and parts[2] == "dataType":
            issues.append(
                _issue(
                    "PROPERTY_TYPE_CHANGE_WITH_INSTANCES",
                    f"{object_type}.{property_name}: cannot change property type because "
                    f"{_plural(count, 'object instance')} exist",
                    path=_property_path(object_type, property_name, "dataType"),
                    suggestion="Archive or migrate all object instances before changing the property type.",
                )
            )
            continue

        if (
            len(parts) == 2
            and change.change_type is ChangeType.ADDED
            and isinstance(change.after, dict)
            and change.after.get("required") is True
            and not _has_non_null_default(change.after)
        ):
            issues.append(
                _issue(
                    "REQUIRED_PROPERTY_WITHOUT_DEFAULT",
                    f"{object_type}.{property_name}: cannot add required property "
                    f"without a non-null default because "
                    f"{_plural(count, 'object instance')} exist",
                    path=_property_path(object_type, property_name),
                    suggestion="Add a non-null default or make the property optional.",
                )
            )
            continue

        if (
            len(parts) == 3
            and parts[2] == "required"
            and change.change_type in (ChangeType.ADDED, ChangeType.CHANGED)
            and change.after is True
        ):
            after_property = _property_after(
                after_object_types.get(object_type),
                property_name,
            )
            if not _has_non_null_default(after_property):
                issues.append(
                    _issue(
                        "REQUIRED_PROPERTY_WITHOUT_DEFAULT",
                        f"{object_type}.{property_name}: cannot make property required "
                        f"without a non-null default because "
                        f"{_plural(count, 'object instance')} exist",
                        path=_property_path(object_type, property_name),
                        suggestion="Add a non-null default before making the property required.",
                    )
                )

    return issues


def _property_after(object_type: Any, property_name: str) -> Any:
    if not isinstance(object_type, dict):
        return None
    properties = object_type.get("properties")
    if not isinstance(properties, list):
        return None
    for property_def in properties:
        if isinstance(property_def, dict) and property_def.get("apiName") == property_name:
            return property_def
    return None


def _link_type_issues(resource: ResourceDiff, count: int) -> list[ValidationIssue]:
    if _is_removed(resource) and count > 0:
        link_type = resource.api_name
        return [
            _issue(
                "LINK_TYPE_HAS_INSTANCES",
                f"{link_type}: cannot remove link type because "
                f"{_plural(count, 'link instance')} exist",
                path=f"LinkType.{link_type}",
                suggestion="Delete all link instances before removing the link type.",
            )
        ]
    return []


def _is_removed(resource: ResourceDiff) -> bool:
    return resource.change_type is ChangeType.REMOVED


def _object_types(pack: Any) -> dict[str, Any]:
    if not isinstance(pack, dict):
        return {}
    spec = pack.get("spec")
    if not isinstance(spec, dict):
        return {}
    items = spec.get("objectTypes")
    if not isinstance(items, list):
        return {}
    return {
        item["apiName"]: item
        for item in items
        if isinstance(item, dict) and isinstance(item.get("apiName"), str)
    }


def _compensation_references(pack: Any) -> dict[str, list[str]]:
    """Map referenced action api name to the actions that reference it."""

    references: dict[str, list[str]] = {}
    if not isinstance(pack, dict):
        return references
    spec = pack.get("spec")
    if not isinstance(spec, dict):
        return references
    actions = spec.get("actionTypes")
    if not isinstance(actions, list):
        return references
    for action in actions:
        if not isinstance(action, dict) or not isinstance(action.get("apiName"), str):
            continue
        governance = action.get("governance")
        compensation = governance.get("compensation") if isinstance(governance, dict) else None
        target = compensation.get("action") if isinstance(compensation, dict) else None
        if isinstance(target, str):
            references.setdefault(target, []).append(action["apiName"])
    return references


def _action_type_issues(
    resource: ResourceDiff,
    references: Mapping[str, list[str]],
) -> list[ValidationIssue]:
    if not _is_removed(resource):
        return []
    referencing_actions = references.get(resource.api_name, [])
    if not referencing_actions:
        return []
    joined = ", ".join(sorted(referencing_actions))
    return [
        _issue(
            "ACTION_TYPE_REFERENCED",
            f"{resource.api_name}: cannot remove action type because it is referenced as "
            f"compensation by {joined}",
            path=f"ActionType.{resource.api_name}",
            suggestion="Remove or update the compensation reference before removing the action.",
        )
    ]


def validate_publish_compatibility(
    before: dict[str, Any],
    after: dict[str, Any],
    inventory: InstanceInventory,
) -> ValidationResult:
    """Return publish-blocking issues caused by existing project data.

    ``before`` is the latest published pack and ``after`` is the draft. When
    there is no published version, callers should skip this check because all
    resources are new and no instances can exist yet.
    """

    diff = diff_packs(before, after)
    compensation_references = _compensation_references(after)
    after_object_types = _object_types(after)
    issues: list[ValidationIssue] = []

    for resource in diff.resources:
        if resource.collection is ResourceCollection.OBJECT_TYPES:
            issues.extend(
                _object_type_issues(
                    resource,
                    inventory.object_count(resource.api_name),
                    after_object_types,
                )
            )
        elif resource.collection is ResourceCollection.LINK_TYPES:
            issues.extend(_link_type_issues(resource, inventory.link_count(resource.api_name)))
        elif resource.collection is ResourceCollection.ACTION_TYPES:
            issues.extend(_action_type_issues(resource, compensation_references))

    return ValidationResult(issues=tuple(issues))
