"""Three-way delta merge engine for ontology branches."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from odp_core.ontology import diff_packs, load_document
from odp_core.ontology.branching import plan_merge

ROOT = Path(__file__).resolve().parents[1]
PACK_FILE = ROOT / "schema" / "examples" / "retail-supply-chain.pack.yaml"


def load_pack() -> dict[str, Any]:
    return load_document(PACK_FILE)


def object_type(pack: dict[str, Any], api_name: str) -> dict[str, Any]:
    return next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == api_name)


def test_non_overlapping_edits_are_combined() -> None:
    base = load_pack()
    main = copy.deepcopy(base)
    branch = copy.deepcopy(base)

    object_type(main, "Order")["displayName"] = "订单（主）"
    object_type(branch, "Order")["description"] = "branch description"

    plan = plan_merge(base, main, branch)

    assert plan.can_merge
    assert plan.conflicts == ()
    merged = object_type(plan.merged_pack, "Order")
    assert merged["displayName"] == "订单（主）"
    assert merged["description"] == "branch description"


def test_same_field_edit_is_a_conflict() -> None:
    base = load_pack()
    main = copy.deepcopy(base)
    branch = copy.deepcopy(base)

    object_type(main, "Order")["displayName"] = "main"
    object_type(branch, "Order")["displayName"] = "branch"

    plan = plan_merge(base, main, branch)

    assert not plan.can_merge
    assert len(plan.conflicts) == 1
    conflict = plan.conflicts[0]
    assert conflict.collection == "objectTypes"
    assert conflict.api_name == "Order"
    assert conflict.path == "displayName"
    assert conflict.branch_change["after"] == "branch"
    assert conflict.main_change["after"] == "main"
    # Safe strategy leaves the main pack untouched.
    assert object_type(plan.merged_pack, "Order")["displayName"] == "main"


def test_branch_wins_and_main_wins_strategies() -> None:
    base = load_pack()
    main = copy.deepcopy(base)
    branch = copy.deepcopy(base)

    object_type(main, "Order")["displayName"] = "main"
    object_type(branch, "Order")["displayName"] = "branch"

    branch_plan = plan_merge(base, main, branch, strategy="branch-wins")
    assert branch_plan.can_merge
    assert object_type(branch_plan.merged_pack, "Order")["displayName"] == "branch"

    main_plan = plan_merge(base, main, branch, strategy="main-wins")
    assert main_plan.can_merge
    assert object_type(main_plan.merged_pack, "Order")["displayName"] == "main"


def test_added_resources_from_both_sides_survive() -> None:
    base = load_pack()
    main = copy.deepcopy(base)
    branch = copy.deepcopy(base)

    def new_type(api_name: str) -> dict[str, Any]:
        return {
            "apiName": api_name,
            "displayName": api_name,
            "primaryKey": "id",
            "titleKey": "id",
            "properties": [],
        }

    main["spec"]["objectTypes"].append(new_type("MainOnly"))
    branch["spec"]["objectTypes"].append(new_type("BranchOnly"))

    plan = plan_merge(base, main, branch)

    assert plan.can_merge
    names = {item["apiName"] for item in plan.merged_pack["spec"]["objectTypes"]}
    assert {"MainOnly", "BranchOnly"} <= names


def test_nested_property_edits_merge_by_identity() -> None:
    base = load_pack()
    main = copy.deepcopy(base)
    branch = copy.deepcopy(base)

    main_props = object_type(main, "Order")["properties"]
    branch_props = object_type(branch, "Order")["properties"]
    next(
        prop for prop in main_props if prop["apiName"] == "orderId"
    )["displayName"] = "Main order id"
    next(
        prop for prop in branch_props if prop["apiName"] == "orderId"
    )["description"] = "branch property description"

    plan = plan_merge(base, main, branch)

    assert plan.can_merge
    merged_props = object_type(plan.merged_pack, "Order")["properties"]
    order_id = next(prop for prop in merged_props if prop["apiName"] == "orderId")
    assert order_id["displayName"] == "Main order id"
    assert order_id["description"] == "branch property description"


def test_removed_resource_on_one_side_and_edit_on_other_conflicts() -> None:
    base = load_pack()
    main = copy.deepcopy(base)
    branch = copy.deepcopy(base)

    removed_api = main["spec"]["linkTypes"][0]["apiName"]
    main["spec"]["linkTypes"] = main["spec"]["linkTypes"][1:]
    branch["spec"]["linkTypes"][0]["displayName"] = "changed"

    plan = plan_merge(base, main, branch)
    assert any(conflict.api_name == removed_api for conflict in plan.conflicts)


def test_diff_round_trip_of_merged_pack() -> None:
    base = load_pack()
    main = copy.deepcopy(base)
    branch = copy.deepcopy(base)
    object_type(main, "Order")["displayName"] = "main"
    object_type(branch, "Order")["description"] = "branch"

    plan = plan_merge(base, main, branch)
    replay = diff_packs(base, plan.merged_pack)
    order_diff = next(
        item for item in replay.resources if item.api_name == "Order"
    )
    assert len(order_diff.changes) >= 2
