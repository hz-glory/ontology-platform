"""Cross-resource branching view over all ontology-defined assets.

A branch snapshots the whole pack, so object types, actions, queries, object
views, automations, explorer panels, entity resolution, protected resources
and multi-source views all travel together. This module makes that global
change set explicit for review, including conflicting edits on the same
resource.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from typing import Any

GLOBAL_COLLECTIONS = (
    "knowledgePages",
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


def plan_resource_maps(
    base_map: dict[str, dict[str, str]],
    main_map: dict[str, dict[str, str]],
    branch_map: dict[str, dict[str, str]],
    collections_to_plan: Sequence[str] = GLOBAL_COLLECTIONS,
    id_field: str = "apiName",
) -> dict[str, Any]:
    """Diff three named resource maps (base/main/branch) with conflict flags."""

    collections: dict[str, list[dict[str, Any]]] = {}
    conflicts: list[dict[str, str]] = []

    for collection in collections_to_plan:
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
                conflicts.append({"collection": collection, id_field: name})
            if status != "unchanged":
                entries.append(
                    {
                        "collection": collection,
                        id_field: name,
                        "status": status,
                        "inMain": m is not None,
                        "inBranch": r is not None,
                    }
                )
        if entries:
            collections[collection] = entries
    return {"collections": collections, "conflicts": conflicts, "canMerge": not conflicts}


EXTERNAL_COLLECTIONS = ("externalApps", "pipelines")
_EXTERNAL_KIND_TO_COLLECTION = {"app": "externalApps", "pipeline": "pipelines"}


def external_config_map(configs: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Normalize a branch/main external-config snapshot into resource maps."""

    result: dict[str, dict[str, str]] = {collection: {} for collection in EXTERNAL_COLLECTIONS}
    for kind, name, config in _iter_external_configs(configs):
        result[_EXTERNAL_KIND_TO_COLLECTION[kind]][name] = json.dumps(
            config, sort_keys=True, default=str, ensure_ascii=False
        )
    return result


def _iter_external_configs(
    configs: dict[str, Any],
) -> Iterator[tuple[str, str, dict[str, Any]]]:
    if not isinstance(configs, dict):
        return
    for kind in ("app", "pipeline"):
        items = configs.get(kind) or {}
        if not isinstance(items, dict):
            continue
        for name, config in items.items():
            if isinstance(name, str) and isinstance(config, dict):
                yield kind, name, config


def plan_global_resources(
    base: dict[str, Any],
    main: dict[str, Any],
    branch: dict[str, Any],
) -> dict[str, Any]:
    """Return per-resource change status with conflicts across all pack collections."""

    return plan_resource_maps(
        global_resource_map(base), global_resource_map(main), global_resource_map(branch)
    )


def plan_external_resources(
    base: dict[str, Any],
    main: dict[str, Any],
    branch: dict[str, Any],
) -> dict[str, Any]:
    """Review external app/pipeline configs in a branch alongside the pack."""

    return plan_resource_maps(
        external_config_map(base),
        external_config_map(main),
        external_config_map(branch),
        EXTERNAL_COLLECTIONS,
        id_field="slug",
    )
