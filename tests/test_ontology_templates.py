from __future__ import annotations

import copy
from pathlib import Path

import pytest

from odp_core.ontology import (
    TemplateNotFoundError,
    ValidationStage,
    find_template_conflicts,
    find_template_overlap,
    list_templates,
    load_json_schema,
    load_template_pack,
    merge_template_pack,
    pack_schema_path,
    schema_root,
    template_warnings,
    validate_pack_semantics,
    validate_schema,
)


def test_builtin_template_metadata_and_counts() -> None:
    templates = list_templates()

    assert [template.name for template in templates] == [
        "discrete-manufacturing",
        "retail-supply-chain",
    ]

    manufacturing = templates[0]
    assert manufacturing.version == "0.1.0"
    assert manufacturing.industry == "manufacturing"
    assert manufacturing.object_count == 32
    assert manufacturing.link_count == 48
    assert manufacturing.action_count == 15
    assert manufacturing.shared_property_count == 5
    assert manufacturing.interface_count == 4
    assert manufacturing.query_count == 4

    retail = templates[1]
    assert retail.version == "0.1.0"
    assert retail.industry == "retail"
    assert retail.object_count == 6
    assert retail.link_count == 6
    assert retail.action_count == 5
    assert retail.shared_property_count == 2
    assert retail.interface_count == 1
    assert retail.query_count == 1


def test_builtin_templates_pass_schema_and_semantic_validation() -> None:
    schema = load_json_schema(pack_schema_path())

    for template in list_templates():
        pack = load_template_pack(template.name)
        result = validate_schema(
            schema,
            pack,
            stage=ValidationStage.PACK_SCHEMA,
        ).merge(validate_pack_semantics(pack))

        assert result.ok, [issue.message for issue in result.issues]
        assert template_warnings(pack).ok


def test_manufacturing_template_has_no_binding_warnings() -> None:
    pack = load_template_pack("discrete-manufacturing")

    result = template_warnings(pack)

    assert result.issues == ()
    for action in pack["spec"]["actionTypes"]:
        object_refs = [
            parameter
            for parameter in action["parameters"]
            if parameter["dataType"]["type"] == "objectRef"
        ]
        assert len(object_refs) == 1


def test_load_template_returns_independent_copy() -> None:
    first = load_template_pack("retail-supply-chain")
    first["metadata"]["name"] = "mutated"

    second = load_template_pack("retail-supply-chain")

    assert second["metadata"]["name"] == "retail-supply-chain"


def test_unknown_template_is_rejected() -> None:
    with pytest.raises(TemplateNotFoundError):
        load_template_pack("missing-template")


def test_template_warnings_cover_bindings_and_ambiguous_target() -> None:
    result = template_warnings(load_template_pack("retail-supply-chain"))

    codes = {issue.code for issue in result.issues}
    assert "TEMPLATE_ROLE_UNBOUND" in codes
    assert "TEMPLATE_GROUP_UNBOUND" in codes
    assert "ACTION_TARGET_AMBIGUOUS" in codes
    assert all(issue.severity.value == "warning" for issue in result.issues)
    assert any("finance-approver" in issue.message for issue in result.issues)
    assert any("AssignSupplier" in issue.message for issue in result.issues)
    assert result.ok


def test_template_merge_keeps_existing_resources_and_adds_missing() -> None:
    template = load_template_pack("retail-supply-chain")
    existing = copy.deepcopy(template)
    existing["spec"]["objectTypes"] = existing["spec"]["objectTypes"][:1]

    overlap = find_template_overlap(existing, template)
    assert any(ref.collection == "objectTypes" and ref.api_name == "Order" for ref in overlap)
    assert find_template_conflicts(existing, template) == ()

    merged = merge_template_pack(existing, template)
    assert len(merged["spec"]["objectTypes"]) == 6

    existing["spec"]["objectTypes"][0]["displayName"] = "Project-specific order"
    conflicts = find_template_conflicts(existing, template)
    assert [(ref.collection, ref.api_name) for ref in conflicts] == [("objectTypes", "Order")]

    merged = merge_template_pack(existing, template)
    order = next(item for item in merged["spec"]["objectTypes"] if item["apiName"] == "Order")
    assert order["displayName"] == "Project-specific order"
    assert len(merged["spec"]["objectTypes"]) == 6


def test_schema_root_honors_odp_schema_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = tmp_path / "schema"
    root.mkdir()
    (root / "odp-ontology-pack.schema.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("ODP_SCHEMA_DIR", str(root))
    schema_root.cache_clear()
    pack_schema_path.cache_clear()

    try:
        assert schema_root() == root.resolve()
        assert pack_schema_path() == root.resolve() / "odp-ontology-pack.schema.json"
    finally:
        schema_root.cache_clear()
        pack_schema_path.cache_clear()
