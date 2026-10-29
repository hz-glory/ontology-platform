from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from odp_core.ontology import load_document
from odp_db.publish_guard import InstanceInventory, validate_publish_compatibility

PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)


def _pack() -> dict[str, Any]:
    pack = load_document(PACK_PATH)
    assert isinstance(pack, dict)
    return copy.deepcopy(pack)


def _object_type(pack: dict[str, Any], api_name: str) -> dict[str, Any]:
    for item in pack["spec"]["objectTypes"]:
        if item["apiName"] == api_name:
            return item
    raise AssertionError(f"object type {api_name} not found")


def _property(pack: dict[str, Any], object_type: str, property_name: str) -> dict[str, Any]:
    for item in _object_type(pack, object_type)["properties"]:
        if item["apiName"] == property_name:
            return item
    raise AssertionError(f"property {property_name} not found")


def _codes(result: Any) -> set[str]:
    return {issue.code for issue in result.errors}


def test_removed_property_is_blocked_only_with_instances() -> None:
    before = _pack()
    after = _pack()
    order = _object_type(after, "Order")
    order["properties"] = [
        item for item in order["properties"] if item["apiName"] != "promisedDeliveryDate"
    ]

    blocked = validate_publish_compatibility(
        before,
        after,
        InstanceInventory(objects={"Order": 3}),
    )
    assert _codes(blocked) == {"PROPERTY_REMOVED_WITH_INSTANCES"}
    issue = blocked.errors[0]
    assert issue.path == "ObjectType.Order.properties.promisedDeliveryDate"
    assert "3 object instances" in issue.message

    allowed = validate_publish_compatibility(before, after, InstanceInventory())
    assert allowed.ok


def test_property_type_and_primary_key_changes_are_blocked() -> None:
    before = _pack()

    type_changed = _pack()
    _property(type_changed, "Order", "promisedDeliveryDate")["dataType"] = {"type": "string"}
    type_result = validate_publish_compatibility(
        before,
        type_changed,
        InstanceInventory(objects={"Order": 1}),
    )
    assert _codes(type_result) == {"PROPERTY_TYPE_CHANGE_WITH_INSTANCES"}
    assert type_result.errors[0].path == (
        "ObjectType.Order.properties.promisedDeliveryDate.dataType"
    )

    key_changed = _pack()
    _object_type(key_changed, "Order")["primaryKey"] = "orderNumber"
    key_result = validate_publish_compatibility(
        before,
        key_changed,
        InstanceInventory(objects={"Order": 1}),
    )
    assert _codes(key_result) == {"PRIMARY_KEY_CHANGE_WITH_INSTANCES"}
    assert key_result.errors[0].path == "ObjectType.Order.primaryKey"

    no_instances = validate_publish_compatibility(
        before,
        key_changed,
        InstanceInventory(),
    )
    assert no_instances.ok


def test_new_required_property_needs_a_non_null_default() -> None:
    before = _pack()
    after = _pack()
    _object_type(after, "Order")["properties"].append(
        {
            "apiName": "priority",
            "displayName": "Priority",
            "dataType": {"type": "string"},
            "required": True,
        }
    )

    missing = validate_publish_compatibility(
        before,
        after,
        InstanceInventory(objects={"Order": 2}),
    )
    assert _codes(missing) == {"REQUIRED_PROPERTY_WITHOUT_DEFAULT"}
    assert missing.errors[0].path == "ObjectType.Order.properties.priority"

    null_default = copy.deepcopy(after)
    _property(null_default, "Order", "priority")["default"] = None
    null_result = validate_publish_compatibility(
        before,
        null_default,
        InstanceInventory(objects={"Order": 2}),
    )
    assert _codes(null_result) == {"REQUIRED_PROPERTY_WITHOUT_DEFAULT"}

    with_default = copy.deepcopy(after)
    _property(with_default, "Order", "priority")["default"] = "normal"
    allowed = validate_publish_compatibility(
        before,
        with_default,
        InstanceInventory(objects={"Order": 2}),
    )
    assert allowed.ok
    assert validate_publish_compatibility(before, after, InstanceInventory()).ok


def test_making_an_existing_property_required_is_checked() -> None:
    before = _pack()
    after = _pack()
    _property(after, "Order", "promisedDeliveryDate")["required"] = True

    blocked = validate_publish_compatibility(
        before,
        after,
        InstanceInventory(objects={"Order": 1}),
    )
    assert _codes(blocked) == {"REQUIRED_PROPERTY_WITHOUT_DEFAULT"}

    _property(after, "Order", "promisedDeliveryDate")["default"] = "2026-01-01"
    allowed = validate_publish_compatibility(
        before,
        after,
        InstanceInventory(objects={"Order": 1}),
    )
    assert allowed.ok


def test_removed_object_and_link_types_are_blocked_by_instances() -> None:
    before = _pack()

    object_removed = _pack()
    object_removed["spec"]["objectTypes"] = [
        item for item in object_removed["spec"]["objectTypes"] if item["apiName"] != "Order"
    ]
    object_result = validate_publish_compatibility(
        before,
        object_removed,
        InstanceInventory(objects={"Order": 5}),
    )
    assert "OBJECT_TYPE_HAS_INSTANCES" in _codes(object_result)
    assert validate_publish_compatibility(before, object_removed, InstanceInventory()).ok

    link_removed = _pack()
    link_removed["spec"]["linkTypes"] = [
        item for item in link_removed["spec"]["linkTypes"] if item["apiName"] != "OrderSupplier"
    ]
    link_result = validate_publish_compatibility(
        before,
        link_removed,
        InstanceInventory(links={"OrderSupplier": 4}),
    )
    assert _codes(link_result) == {"LINK_TYPE_HAS_INSTANCES"}
    assert link_result.errors[0].path == "LinkType.OrderSupplier"
    assert validate_publish_compatibility(before, link_removed, InstanceInventory()).ok


def test_removed_action_is_blocked_when_used_as_compensation() -> None:
    before = _pack()
    after = _pack()
    after["spec"]["actionTypes"] = [
        item for item in after["spec"]["actionTypes"] if item["apiName"] != "ReverseRefund"
    ]

    referenced = validate_publish_compatibility(before, after, InstanceInventory())
    assert _codes(referenced) == {"ACTION_TYPE_REFERENCED"}
    assert referenced.errors[0].path == "ActionType.ReverseRefund"
    assert "ApproveRefund" in referenced.errors[0].message

    unreferenced = _pack()
    unreferenced["spec"]["actionTypes"] = [
        item for item in unreferenced["spec"]["actionTypes"] if item["apiName"] != "AssignSupplier"
    ]
    assert validate_publish_compatibility(before, unreferenced, InstanceInventory()).ok
