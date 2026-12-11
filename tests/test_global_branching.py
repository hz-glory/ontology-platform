"""Cross-resource branch planning (Global Branching)."""

from __future__ import annotations

from odp_core.ontology.global_branching import plan_global_resources


def _pack(**spec: object) -> dict[str, object]:
    return {"spec": dict(spec)}


def test_global_plan_reports_changes_across_collections() -> None:
    base = _pack(
        objectTypes=[{"apiName": "Order", "displayName": "Order"}],
        actionTypes=[{"apiName": "Approve", "displayName": "Approve"}],
    )
    main = _pack(
        objectTypes=[{"apiName": "Order", "displayName": "Order"}],
        actionTypes=[{"apiName": "Approve", "displayName": "Approve"}],
        automations=[{"apiName": "autoApprove", "displayName": "Auto"}],
    )
    branch = _pack(
        objectTypes=[{"apiName": "Order", "displayName": "Sales order"}],
        actionTypes=[{"apiName": "Approve", "displayName": "Approve"}],
        automations=[{"apiName": "autoApprove", "displayName": "Auto"}],
        explorerCharts=[{"apiName": "ordersByStatus", "displayName": "By status"}],
    )
    plan = plan_global_resources(base, main, branch)

    statuses = {
        (item["collection"], item["apiName"]): item["status"]
        for items in plan["collections"].values()
        for item in items
    }
    assert statuses[("objectTypes", "Order")] == "branch_added" or statuses[
        ("objectTypes", "Order")
    ] == "applied"
    assert statuses[("automations", "autoApprove")] == "applied"
    assert statuses[("explorerCharts", "ordersByStatus")] == "branch_added"
    assert plan["canMerge"]


def test_global_plan_reports_same_resource_conflict() -> None:
    base = _pack(actionTypes=[{"apiName": "Approve", "displayName": "Approve"}])
    main = _pack(actionTypes=[{"apiName": "Approve", "displayName": "Main version"}])
    branch = _pack(actionTypes=[{"apiName": "Approve", "displayName": "Branch version"}])
    plan = plan_global_resources(base, main, branch)
    assert not plan["canMerge"]
    assert {"collection": "actionTypes", "apiName": "Approve"} in plan["conflicts"]
