"""Unit tests for external config branch planning."""

from __future__ import annotations

from odp_core.ontology.global_branching import (
    external_config_map,
    plan_external_resources,
)


def test_external_config_map_normalizes_kinds() -> None:
    mapped = external_config_map({"app": {"web": {"a": 1}}, "pipeline": {"etl": {"b": 2}}})
    assert set(mapped["externalApps"]) == {"web"}
    assert set(mapped["pipelines"]) == {"etl"}
    assert external_config_map({"bad": {"x": {}}}) == {"externalApps": {}, "pipelines": {}}


def test_plan_external_resources_statuses() -> None:
    base = {"app": {"shared": {"v": 1}, "gone": {"v": 1}}}
    main = {"app": {"shared": {"v": 3}, "new": {"v": 1}}}
    branch = {
        "app": {"shared": {"v": 2}, "gone": {"v": 1}, "only-branch": {"v": 1}}
    }
    plan = plan_external_resources(base, main, branch)
    statuses = {
        item["slug"]: item["status"]
        for items in plan["collections"].values()
        for item in items
    }
    assert statuses["shared"] == "conflict"
    assert statuses["gone"] == "main_removed"
    assert statuses["new"] == "main_added"
    assert statuses["only-branch"] == "branch_added"
    assert plan["conflicts"] == [{"collection": "externalApps", "slug": "shared"}]
    assert plan["canMerge"] is False
