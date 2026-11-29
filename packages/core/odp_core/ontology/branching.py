"""Three-way delta merge for ontology branches.

A branch is created from a published base pack.  The main draft can keep
evolving while the branch is being edited, so merging needs a three-way
comparison: ``base`` → ``main`` and ``base`` → ``branch``.  Non-overlapping
changes are combined; overlapping edits to the same resource field are
reported as conflicts instead of being silently overwritten.

The engine works on the structural diff produced by :func:`diff_packs` and
never executes code from the packs — it only sets/removes JSON values.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from odp_core.ontology.diff import (
    ChangeType,
    FieldChange,
    OntologyDiff,
    ResourceDiff,
    diff_packs,
)

MergeStrategy = Literal["safe", "branch-wins", "main-wins"]

_RESOURCE_KEY = ""


@dataclass(frozen=True, slots=True)
class MergeConflict:
    """One overlapping edit between the main draft and a branch."""

    collection: str
    api_name: str
    path: str
    branch_change: dict[str, Any]
    main_change: dict[str, Any]

    @property
    def location(self) -> str:
        suffix = f".{self.path}" if self.path else ""
        return f"{self.collection}/{self.api_name}{suffix}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "collection": self.collection,
            "apiName": self.api_name,
            "path": self.path,
            "location": self.location,
            "branchChange": self.branch_change,
            "mainChange": self.main_change,
        }


@dataclass(frozen=True, slots=True)
class MergePlan:
    """Result of a three-way merge analysis, including the combined pack."""

    branch_diff: OntologyDiff
    main_diff: OntologyDiff
    conflicts: tuple[MergeConflict, ...]
    strategy: MergeStrategy
    merged_pack: dict[str, Any]

    @property
    def can_merge(self) -> bool:
        return not self.conflicts or self.strategy != "safe"

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "canMerge": self.can_merge,
            "conflicts": [conflict.to_dict() for conflict in self.conflicts],
            "branchDiff": self.branch_diff.to_dict(),
            "mainDiff": self.main_diff.to_dict(),
        }


def _change_key(resource: ResourceDiff, change: FieldChange) -> tuple[str, str, str]:
    return (resource.collection.value, resource.api_name, change.path)


def _resource_changes(diff: OntologyDiff) -> dict[tuple[str, str], list[FieldChange]]:
    grouped: dict[tuple[str, str], list[FieldChange]] = {}
    for resource in diff.resources:
        key = (resource.collection.value, resource.api_name)
        if resource.change_type is ChangeType.ADDED:
            grouped.setdefault(key, []).append(
                FieldChange(path=_RESOURCE_KEY, change_type=ChangeType.ADDED, after=resource.after)
            )
        elif resource.change_type is ChangeType.REMOVED:
            grouped.setdefault(key, []).append(
                FieldChange(path=_RESOURCE_KEY, change_type=ChangeType.REMOVED, before=resource.before)
            )
        else:
            grouped.setdefault(key, []).extend(resource.changes)
    return grouped


def _detect_conflicts(
    branch: Mapping[tuple[str, str], list[FieldChange]],
    main: Mapping[tuple[str, str], list[FieldChange]],
) -> tuple[MergeConflict, ...]:
    conflicts: list[MergeConflict] = []
    for key in sorted(set(branch) & set(main)):
        branch_changes = {change.path: change for change in branch[key]}
        main_changes = {change.path: change for change in main[key]}
        branch_whole = branch_changes.get(_RESOURCE_KEY)
        main_whole = main_changes.get(_RESOURCE_KEY)
        if branch_whole is not None or main_whole is not None:
            # One side replaced or removed the whole resource: every edit from
            # the other side is potentially lost.  Report a single conflict.
            conflicts.append(
                MergeConflict(
                    collection=key[0],
                    api_name=key[1],
                    path=_RESOURCE_KEY,
                    branch_change=(branch_whole or next(iter(branch_changes.values()))).to_dict(),
                    main_change=(main_whole or next(iter(main_changes.values()))).to_dict(),
                )
            )
            continue
        for path in sorted(set(branch_changes) & set(main_changes)):
            conflicts.append(
                MergeConflict(
                    collection=key[0],
                    api_name=key[1],
                    path=path,
                    branch_change=branch_changes[path].to_dict(),
                    main_change=main_changes[path].to_dict(),
                )
            )
    return tuple(conflicts)


def _set_path(node: Any, parts: Iterable[str], change: FieldChange) -> None:
    parts = list(parts)
    if not parts:
        return
    part = parts[0]
    last = len(parts) == 1

    if isinstance(node, list):
        index = next(
            (
                position
                for position, item in enumerate(node)
                if isinstance(item, dict)
                and (item.get("apiName") == part or item.get("name") == part)
            ),
            None,
        )
        if last:
            if change.change_type is ChangeType.REMOVED:
                if index is not None:
                    node.pop(index)
            elif change.change_type is ChangeType.ADDED:
                if index is None and change.after is not None:
                    node.append(copy.deepcopy(change.after))
            elif index is not None and change.after is not None:
                node[index] = copy.deepcopy(change.after)
        elif index is not None:
            _set_path(node[index], parts[1:], change)
        return

    if not isinstance(node, dict):
        return
    if last:
        if change.change_type is ChangeType.REMOVED:
            node.pop(part, None)
        else:
            node[part] = copy.deepcopy(change.after)
        return
    child = node.get(part)
    if not isinstance(child, (dict, list)):
        child = {} if change.change_type is not ChangeType.REMOVED else None
        if child is None:
            return
        node[part] = child
    _set_path(child, parts[1:], change)


def apply_changes(
    base_pack: dict[str, Any],
    changes: Mapping[tuple[str, str], list[FieldChange]],
) -> dict[str, Any]:
    """Apply grouped field changes to a copy of ``base_pack``."""

    result = copy.deepcopy(base_pack)
    spec = result.setdefault("spec", {})
    if not isinstance(spec, dict):
        return result

    for (collection, api_name), field_changes in changes.items():
        items = spec.get(collection)
        if not isinstance(items, list):
            if any(change.change_type is ChangeType.ADDED for change in field_changes):
                spec[collection] = items = []
            else:
                continue

        index = next(
            (
                position
                for position, item in enumerate(items)
                if isinstance(item, dict) and item.get("apiName") == api_name
            ),
            None,
        )
        for change in field_changes:
            if change.path == _RESOURCE_KEY:
                if change.change_type is ChangeType.REMOVED:
                    if index is not None:
                        items.pop(index)
                        index = None
                elif change.change_type is ChangeType.ADDED and change.after is not None:
                    if index is None:
                        items.append(copy.deepcopy(change.after))
                        index = len(items) - 1
                    else:
                        items[index] = copy.deepcopy(change.after)
                continue
            if index is None:
                continue
            _set_path(items[index], change.path.split("."), change)

    return result


def plan_merge(
    base_pack: dict[str, Any],
    main_pack: dict[str, Any],
    branch_pack: dict[str, Any],
    *,
    strategy: MergeStrategy = "safe",
) -> MergePlan:
    """Compute a three-way merge plan from ``base`` to ``main`` + ``branch``."""

    branch_diff = diff_packs(base_pack, branch_pack)
    main_diff = diff_packs(base_pack, main_pack)
    branch_changes = _resource_changes(branch_diff)
    main_changes = _resource_changes(main_diff)
    conflicts = _detect_conflicts(branch_changes, main_changes)

    if strategy == "branch-wins":
        # Start from main but let every branch edit win, including conflicts.
        merged = apply_changes(main_pack, branch_changes)
    elif strategy == "main-wins":
        # Start from the branch but keep every main edit, including conflicts.
        merged = apply_changes(branch_pack, main_changes)
    else:
        merged = (
            copy.deepcopy(main_pack)
            if conflicts
            else apply_changes(main_pack, branch_changes)
        )

    return MergePlan(
        branch_diff=branch_diff,
        main_diff=main_diff,
        conflicts=conflicts,
        strategy=strategy,
        merged_pack=merged,
    )
