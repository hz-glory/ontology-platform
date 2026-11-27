from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from odp_core.ontology import (
    ChangeType,
    ResourceCollection,
    diff_packs,
    load_document,
)

ROOT = Path(__file__).resolve().parents[1]
PACK_FILE = ROOT / "schema" / "examples" / "retail-supply-chain.pack.yaml"


def load_pack() -> dict[str, Any]:
    return load_document(PACK_FILE)


def object_type(pack: dict[str, Any], api_name: str) -> dict[str, Any]:
    return next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == api_name)


def action_type(pack: dict[str, Any], api_name: str) -> dict[str, Any]:
    return next(item for item in pack["spec"]["actionTypes"] if item["apiName"] == api_name)


def resource(diff: Any, collection: ResourceCollection, api_name: str) -> Any:
    return next(
        item
        for item in diff.resources
        if item.collection is collection and item.api_name == api_name
    )


def test_identical_packs_have_empty_diff() -> None:
    pack = load_pack()

    result = diff_packs(pack, copy.deepcopy(pack))

    assert result.is_empty
    assert result.summary == {"added": 0, "removed": 0, "changed": 0, "total": 0}


def test_added_resource_contains_full_after_payload() -> None:
    before = load_pack()
    after = copy.deepcopy(before)
    after["spec"]["objectTypes"].append(
        {"apiName": "Invoice", "displayName": "Invoice", "properties": []}
    )

    result = diff_packs(before, after)
    changed = resource(result, ResourceCollection.OBJECT_TYPES, "Invoice")

    assert changed.change_type is ChangeType.ADDED
    assert changed.before is None
    assert changed.after == {
        "apiName": "Invoice",
        "displayName": "Invoice",
        "properties": [],
    }


def test_removed_resource_contains_full_before_payload() -> None:
    before = load_pack()
    removed = before["spec"]["linkTypes"][0]
    after = copy.deepcopy(before)
    after["spec"]["linkTypes"] = after["spec"]["linkTypes"][1:]

    result = diff_packs(before, after)
    changed = resource(result, ResourceCollection.LINK_TYPES, removed["apiName"])

    assert changed.change_type is ChangeType.REMOVED
    assert changed.before == removed
    assert changed.after is None


def test_object_property_add_change_and_remove_are_expanded() -> None:
    before = load_pack()
    after = copy.deepcopy(before)
    order = object_type(after, "Order")
    order["properties"] = [
        item for item in order["properties"] if item["apiName"] != "promisedDeliveryDate"
    ]
    order["properties"].append(
        {
            "apiName": "customerNote",
            "displayName": "Customer note",
            "dataType": {"type": "string"},
            "required": False,
        }
    )
    order_number = next(item for item in order["properties"] if item["apiName"] == "orderNumber")
    order_number["required"] = False
    order_number["dataType"] = {"type": "integer"}

    result = diff_packs(before, after)
    changed = resource(result, ResourceCollection.OBJECT_TYPES, "Order")
    changes = {change.path: change for change in changed.changes}

    assert changed.change_type is ChangeType.CHANGED
    assert changed.before is None
    assert changed.after is None
    assert changes["properties.customerNote"].change_type is ChangeType.ADDED
    assert changes["properties.promisedDeliveryDate"].change_type is ChangeType.REMOVED
    assert changes["properties.orderNumber.required"].change_type is ChangeType.CHANGED
    assert changes["properties.orderNumber.dataType.type"].before == "string"
    assert changes["properties.orderNumber.dataType.type"].after == "integer"


def test_default_value_change_is_reported() -> None:
    before = load_pack()
    after = copy.deepcopy(before)
    order = object_type(after, "Order")
    order_number = next(item for item in order["properties"] if item["apiName"] == "orderNumber")
    order_number["default"] = "ORD-0001"

    result = diff_packs(before, after)
    changed = resource(result, ResourceCollection.OBJECT_TYPES, "Order")

    assert changed.changes[0].path == "properties.orderNumber.default"
    assert changed.changes[0].before is None
    assert changed.changes[0].after == "ORD-0001"


def test_property_reorder_is_not_reported_as_change() -> None:
    before = load_pack()
    after = copy.deepcopy(before)
    order = object_type(after, "Order")
    order["properties"].reverse()

    result = diff_packs(before, after)

    assert result.is_empty


def test_action_parameter_changes_are_reported() -> None:
    before = load_pack()
    after = copy.deepcopy(before)
    action = action_type(after, "ApproveRefund")
    approved_amount = next(
        item for item in action["parameters"] if item["name"] == "approvedAmount"
    )
    approved_amount["required"] = False

    result = diff_packs(before, after)
    changed = resource(result, ResourceCollection.ACTION_TYPES, "ApproveRefund")

    assert changed.changes[0].path == "parameters.approvedAmount.required"
    assert changed.changes[0].before is True
    assert changed.changes[0].after is False


def test_diff_groups_and_summary_are_serializable() -> None:
    before = load_pack()
    after = copy.deepcopy(before)
    after["spec"]["objectTypes"].append(
        {"apiName": "Invoice", "displayName": "Invoice", "properties": []}
    )
    after["spec"]["linkTypes"] = after["spec"]["linkTypes"][1:]
    action = action_type(after, "RejectRefund")
    action["displayName"] = "Reject refund request"

    result = diff_packs(before, after)
    payload = result.to_dict()

    assert payload["summary"] == {"added": 1, "removed": 1, "changed": 1, "total": 3}
    assert payload["objectTypes"]["added"][0]["apiName"] == "Invoice"
    assert payload["linkTypes"]["removed"][0]["apiName"] == "OrderSupplier"
    assert payload["actionTypes"]["changed"][0]["apiName"] == "RejectRefund"
    assert set(payload) == {
        "summary",
        "objectTypes",
        "linkTypes",
        "actionTypes",
        "sharedPropertyTypes",
        "entityResolutions",
        "qualityRules",
        "objectPolicies",
        "automations",
        "objectViews",
        "functions",
        "valueTypes",
        "typeGroups",
        "interfaces",
        "queryTypes",
    }


def test_diff_requires_pack_objects() -> None:
    with pytest.raises(ValueError, match="requires two pack objects"):
        diff_packs([], {})  # type: ignore[arg-type]
