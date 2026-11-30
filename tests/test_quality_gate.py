"""Core quality gate evaluation (write-time enforcement)."""

from __future__ import annotations

from odp_core.ontology import enforced_rules, evaluate_write_quality


def test_warn_rules_are_not_enforced() -> None:
    rules = [
        {
            "apiName": "validStatus",
            "objectType": "Order",
            "property": "status",
            "kind": "enum",
            "value": "submitted,fulfilled",
            "severity": "error",
        }
    ]
    assert enforced_rules(rules) == []
    assert evaluate_write_quality(rules, "Order", {"status": "draft"}) == []


def test_block_rule_is_reported() -> None:
    rules = [
        {
            "apiName": "validStatus",
            "objectType": "Order",
            "property": "status",
            "kind": "enum",
            "value": "submitted,fulfilled",
            "enforcement": "block",
        }
    ]
    violations = evaluate_write_quality(rules, "Order", {"status": "draft"})
    assert len(violations) == 1
    assert violations[0].rule == "validStatus"
    assert violations[0].enforcement == "block"
    assert violations[0].property == "status"


def test_quarantine_rule_is_reported() -> None:
    rules = [
        {
            "apiName": "positiveAmount",
            "objectType": "Order",
            "property": "amount",
            "kind": "range",
            "minimum": 0,
            "enforcement": "quarantine",
        }
    ]
    violations = evaluate_write_quality(rules, "Order", {"amount": -5})
    assert len(violations) == 1
    assert violations[0].enforcement == "quarantine"
    assert evaluate_write_quality(rules, "Order", {"amount": 5}) == []


def test_required_regex_and_rules_ignore_other_types() -> None:
    rules = [
        {
            "apiName": "codeFormat",
            "objectType": "Order",
            "property": "code",
            "kind": "regex",
            "value": "[A-Z]{3}",
            "enforcement": "block",
        },
        {
            "apiName": "otherType",
            "objectType": "Refund",
            "property": "code",
            "kind": "required",
            "enforcement": "block",
        },
    ]
    assert len(evaluate_write_quality(rules, "Order", {"code": "abc"})) == 1
    assert evaluate_write_quality(rules, "Order", {"code": "ABC"}) == []
