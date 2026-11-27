"""Apply L2/L3 semantic patches to a base ontology pack (R4-6)."""

from __future__ import annotations

import copy
from typing import Any, cast

from .validator import validate_overlay_semantics

COLLECTIONS: dict[str, str] = {
    "ObjectType": "objectTypes",
    "LinkType": "linkTypes",
    "ActionType": "actionTypes",
    "Interface": "interfaces",
    "SharedPropertyType": "sharedPropertyTypes",
    "QueryType": "queryTypes",
}


class OverlayError(ValueError):
    """Raised when an overlay cannot be applied."""


def _resources(pack: dict[str, Any], collection: str) -> list[dict[str, Any]]:
    spec = cast(dict[str, Any], pack.get("spec") or {})
    items = spec.get(collection) or []
    return [item for item in items if isinstance(item, dict)]


def _find(resources: list[dict[str, Any]], api_name: str) -> dict[str, Any] | None:
    return next((item for item in resources if item.get("apiName") == api_name), None)


def plan_overlay(base: dict[str, Any], overlay: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a human-readable plan after validating overlay references."""

    result = validate_overlay_semantics(base, overlay)
    if not result.ok:
        raise OverlayError("; ".join(issue.message for issue in result.errors))
    patches = cast(dict[str, Any], overlay.get("spec") or {}).get("patches") or []
    steps: list[dict[str, Any]] = []
    for patch in patches:
        if not isinstance(patch, dict):
            continue
        target = cast(dict[str, Any], patch.get("target") or {})
        steps.append(
            {
                "op": patch.get("op"),
                "kind": target.get("kind"),
                "apiName": target.get("apiName"),
                "path": target.get("path", ""),
                "reason": patch.get("reason"),
                "ticket": patch.get("ticket"),
            }
        )
    return steps


def _segments(path: str) -> list[str]:
    return [segment for segment in path.split(".") if segment]


def _patch_field(resource: dict[str, Any], path: str, op: Any, value: Any) -> None:
    segments = _segments(path)
    if not segments:
        raise OverlayError("overlay target path is required")
    container: Any = resource
    for segment in segments[:-1]:
        child = container.get(segment) if isinstance(container, dict) else None
        if not isinstance(child, dict):
            child = {}
            if isinstance(container, dict):
                container[segment] = child
        container = child
    leaf = segments[-1]
    current = container.get(leaf) if isinstance(container, dict) else None
    if isinstance(current, list):
        items = copy.deepcopy(current)
        if op == "add":
            items.append(copy.deepcopy(value))
        elif op == "replace":
            if isinstance(value, dict) and "apiName" in value:
                name = value["apiName"]
                for index, item in enumerate(items):
                    if isinstance(item, dict) and item.get("apiName") == name:
                        items[index] = copy.deepcopy(value)
                        break
                else:
                    items.append(copy.deepcopy(value))
            else:
                items = copy.deepcopy(value) if isinstance(value, list) else items
        elif op == "remove":
            name = value.get("apiName") if isinstance(value, dict) else value
            items = [item for item in items if not (isinstance(item, dict) and item.get("apiName") == name)]
        else:
            raise OverlayError(f"unsupported list patch op: {op}")
        container[leaf] = items
    elif op in {"add", "replace"}:
        container[leaf] = copy.deepcopy(value)
    elif op == "remove":
        container.pop(leaf, None)
    else:
        raise OverlayError(f"unsupported field patch op: {op}")


def apply_overlay(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Apply overlay patches to a deep copy of the base pack."""

    plan_overlay(base, overlay)
    merged = copy.deepcopy(base)
    spec = cast(dict[str, Any], merged.setdefault("spec", {}))
    patches = cast(dict[str, Any], overlay.get("spec") or {}).get("patches") or []
    for patch in patches:
        if not isinstance(patch, dict):
            continue
        target = cast(dict[str, Any], patch.get("target") or {})
        collection = COLLECTIONS.get(str(target.get("kind")))
        if collection is None:
            raise OverlayError(f"unsupported overlay target kind: {target.get('kind')}")
        resources = _resources(merged, collection)
        api_name = str(target.get("apiName"))
        path = str(target.get("path") or "")
        value = patch.get("value")
        op = patch.get("op")
        if not path:
            # Patch an entire resource (add/replace/remove by apiName).
            existing = _find(resources, api_name)
            if op == "add":
                if existing is not None:
                    raise OverlayError(f"overlay add conflicts with existing {api_name}")
                if isinstance(value, dict):
                    resources.append(copy.deepcopy(value))
            elif op == "replace":
                if existing is None:
                    raise OverlayError(f"overlay replace target not found: {api_name}")
                if isinstance(value, dict):
                    resources[resources.index(existing)] = copy.deepcopy(value)
            elif op == "remove":
                if existing is not None:
                    resources.remove(existing)
            else:
                raise OverlayError(f"unsupported resource patch op: {op}")
        else:
            resource = _find(resources, api_name)
            if resource is None:
                raise OverlayError(f"overlay target not found: {api_name}")
            _patch_field(resource, path, op, value)
        spec[collection] = resources
    return merged
