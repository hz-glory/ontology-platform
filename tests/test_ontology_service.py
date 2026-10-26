from __future__ import annotations

from odp_db.ontology_service import default_schema_path, derive_action_target


def test_default_schema_path_points_at_pack_schema() -> None:
    path = default_schema_path()

    assert path.name == "odp-ontology-pack.schema.json"
    assert path.is_file()


def test_derive_action_target_requires_one_single_object_ref() -> None:
    assert (
        derive_action_target(
            {
                "parameters": [
                    {"name": "order", "dataType": {"type": "objectRef", "objectType": "Order"}},
                    {"name": "reason", "dataType": {"type": "string"}},
                ]
            }
        )
        == "Order"
    )

    assert (
        derive_action_target(
            {
                "parameters": [
                    {"name": "order", "dataType": {"type": "objectRef", "objectType": "Order"}},
                    {
                        "name": "supplier",
                        "dataType": {"type": "objectRef", "objectType": "Supplier"},
                    },
                ]
            }
        )
        is None
    )

    assert (
        derive_action_target(
            {
                "parameters": [
                    {
                        "name": "orders",
                        "multiple": True,
                        "dataType": {"type": "objectRef", "objectType": "Order"},
                    }
                ]
            }
        )
        is None
    )
