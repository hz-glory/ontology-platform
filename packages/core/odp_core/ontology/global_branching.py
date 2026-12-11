"""Cross-resource branching view over all ontology-defined assets.

A branch snapshots the whole pack, so object types, actions, queries, object
views, automations, explorer panels, entity resolution, protected resources
and multi-source views all travel together. This module makes that global
change set explicit for review, including conflicting edits on the same
resource.
"""

from __future__ import annotations

import json
from typing import Any

GLOBAL_COLLECTIONS = (
    "objectTypes",
    "actionTypes",
    "queryTypes",
    "objectViews",
    "automations",
    "explorerCharts",
    "explorerComparisons",
    "explorerPivots",
    "entityResolutions",
    "protectedResources",
    "multiSourceViews",
)


def global_resource_map(pack: dict[str, Any]) -> dict[str, dict[str, str]]:
    spec = pack.get("spec") if isinstance(pack, dict) else None
    result: dict[str, dict[str, str]] = {}
    for collection in GLOBAL_COLLECTIONS:
        items = spec.get(collection) if isinstance(spec, dict) else None
        entries: dict[str, str] = {}
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
                continue
            entries[str(item["apiName"])] = json.dumps(
                item, sort_keys=True, default=str, ensure_ascii=False
            )
        result[collection] = entries
    return result


def plan_global_resources(
    base: dict[str, Any],
    main: dict[str, Any],
    branch: dict[str, Any],
) -> dict[str, Any]:
    """Return per-resource change status with conflicts across all collections."""

    base_map = global_resource_map(base)
    main_map = global_resource_map(main)
    branch_map = global_resource_map(branch)
    collections: dict[str, list[dict[str, Any]]] = {}
    conflicts: list[dict[str, str]] = []

    for collection in GLOBAL_COLLECTIONS:
        entries: list[dict[str, Any]] = []
        names = sorted(
            set(base_map.get(collection, {}))
            | set(main_map.get(collection, {}))
            | set(branch_map.get(collection, {}))
        )
        for name in names:
            b = base_map.get(collection, {}).get(name)
            m = main_map.get(collection, {}).get(name)
            r = branch_map.get(collection, {}).get(name)
            if m == r:
                status = "unchanged" if m == b else "applied"
            elif m == b:
                status = "branch_added" if r is not None else "branch_removed"
            elif r == b:
                status = "main_added" if m is not None else "main_removed"
            else:
                status = "conflict"
                conflicts.append(
                    {"collection": collection, "apiName": name}
                )
            if status != "unchanged":
                entries.append(
                    {
                        "collection": collection,
                        "apiName": name,
                        "status": status,
                        "inMain": m is not None,
                        "inBranch": r is not None,
                    }
                )
        if entries:
            collections[collection] = entries
    return {"collections": collections, "conflicts": conflicts, "canMerge": not conflicts}
