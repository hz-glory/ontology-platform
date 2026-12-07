"""Protected ontology resources and change detection for governed branches."""

from __future__ import annotations

import json
from typing import Any

PROTECTED_COLLECTIONS = ("objectTypes", "actionTypes", "queryTypes", "objectViews", "automations")


def protected_resources_for(pack: dict[str, Any]) -> list[dict[str, Any]]:
    spec = pack.get("spec") if isinstance(pack, dict) else None
    items = spec.get("protectedResources") if isinstance(spec, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _resource_map(pack: dict[str, Any], collection: str) -> dict[str, str]:
    spec = pack.get("spec") if isinstance(pack, dict) else None
    items = spec.get(collection) if isinstance(spec, dict) else None
    result: dict[str, str] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        name = item.get("apiName")
        if isinstance(name, str):
            result[name] = json.dumps(item, sort_keys=True, default=str, ensure_ascii=False)
    return result


def protected_changes(
    before: dict[str, Any], after: dict[str, Any]
) -> list[dict[str, Any]]:
    """Return protections whose declared resources changed between two packs."""

    found: list[dict[str, Any]] = []
    for protection in protected_resources_for(after) or protected_resources_for(before):
        changes: list[dict[str, str]] = []
        declared = protection.get("resources") or {}
        for collection in PROTECTED_COLLECTIONS:
            names = declared.get(collection) or []
            if not isinstance(names, list):
                continue
            old = _resource_map(before, collection)
            new = _resource_map(after, collection)
            for name in names:
                if not isinstance(name, str):
                    continue
                if name not in old and name not in new:
                    continue
                if name not in old:
                    changes.append({"collection": collection, "name": name, "kind": "added"})
                elif name not in new:
                    changes.append({"collection": collection, "name": name, "kind": "removed"})
                elif old[name] != new[name]:
                    changes.append({"collection": collection, "name": name, "kind": "changed"})
        if changes:
            found.append({**protection, "changes": changes})
    return found
