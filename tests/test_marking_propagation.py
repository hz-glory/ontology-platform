"""Unit tests for declared multi-hop marking propagation config."""

from __future__ import annotations

import copy
from pathlib import Path

from odp_core.ontology import (
    ValidationStage,
    load_document,
    load_json_schema,
    validate_pack_semantics,
    validate_schema,
)
from odp_db.marking_propagation import Constraints, rules_for_version

ROOT = Path(__file__).resolve().parents[1]
PACK_PATH = ROOT / "schema" / "examples" / "retail-supply-chain.pack.yaml"
PACK_SCHEMA = ROOT / "schema" / "odp-ontology-pack.schema.json"


def _validate(pack: dict[str, object]) -> set[str]:
    result = validate_schema(
        load_json_schema(PACK_SCHEMA), pack, stage=ValidationStage.PACK_SCHEMA
    ).merge(validate_pack_semantics(pack))
    return {issue.code for issue in result.errors}


def _pack_with_rule() -> dict[str, object]:
    pack = copy.deepcopy(load_document(PACK_PATH))
    pack["spec"]["markingPropagations"] = [  # type: ignore[index]
        {
            "apiName": "orderRefundMarking",
            "objectType": "Order",
            "links": ["OrderRefund", "RefundDecisionLink"],
            "maxHops": 2,
        }
    ]
    return pack


def test_valid_propagation_rule_and_rules_reader() -> None:
    pack = _pack_with_rule()
    assert _validate(pack) == set()
    version = type("Version", (), {"schema_json": pack})()
    rules = rules_for_version(version, "Order")  # type: ignore[arg-type]
    assert len(rules) == 1
    assert rules[0].links == ("OrderRefund", "RefundDecisionLink")
    assert rules[0].max_hops == 2
    assert rules_for_version(version, "Refund") == ()  # type: ignore[arg-type]


def test_propagation_semantic_errors() -> None:
    unknown_object = _pack_with_rule()
    unknown_object["spec"]["markingPropagations"][0]["objectType"] = "Missing"  # type: ignore[index]
    assert "MARKING_PROPAGATION_OBJECT_NOT_FOUND" in _validate(unknown_object)

    unknown_link = _pack_with_rule()
    unknown_link["spec"]["markingPropagations"][0]["links"] = [  # type: ignore[index]
        "OrderRefund",
        "NoSuchLink",
    ]
    assert "MARKING_PROPAGATION_LINK_NOT_FOUND" in _validate(unknown_link)

    broken_chain = _pack_with_rule()
    broken_chain["spec"]["markingPropagations"][0]["links"] = [  # type: ignore[index]
        "OrderShipment",
        "RefundDecisionLink",
    ]
    assert "MARKING_PROPAGATION_CHAIN_BROKEN" in _validate(broken_chain)

    duplicate = _pack_with_rule()
    duplicate["spec"]["markingPropagations"].append(  # type: ignore[index]
        copy.deepcopy(duplicate["spec"]["markingPropagations"][0])  # type: ignore[index]
    )
    assert "DUPLICATE_API_NAME" in _validate(duplicate)

    too_short = _pack_with_rule()
    too_short["spec"]["markingPropagations"][0]["links"] = ["OrderRefund"]  # type: ignore[index]
    assert _validate(too_short)  # schema requires at least two links


def test_constraints_merge_is_monotonic() -> None:
    first = Constraints("internal", frozenset({"FINANCE"}))
    second = Constraints("restricted", frozenset({"QUALITY"}))
    merged = first.merge(second)
    assert merged.classification == "restricted"
    assert merged.markings == frozenset({"FINANCE", "QUALITY"})
    assert first.classification == "internal"  # immutable
