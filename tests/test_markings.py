"""Classification and markings decisions (R4 CBAC)."""

from __future__ import annotations

import uuid

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import (
    CELL_CLASSIFICATION_KEY,
    CELL_MARKINGS_KEY,
    classification_allowed,
    mask_cell_data,
    masked_properties,
    object_allowed,
)


def _principal(roles: set[Role], groups: set[str] | None = None) -> Principal:
    return Principal(
        subject="markings-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset(roles),
        groups=frozenset(groups or set()),
        tenant_id=uuid.uuid4(),
    )


def test_classification_clearance_and_group_override() -> None:
    viewer = _principal({Role.VIEWER})
    assert classification_allowed(viewer, "internal")
    assert not classification_allowed(viewer, "confidential")
    owner = _principal({Role.OWNER})
    assert classification_allowed(owner, "restricted")
    cleared = _principal({Role.VIEWER}, {"clearance:restricted"})
    assert classification_allowed(cleared, "restricted")


def test_object_and_property_markings() -> None:
    config = {
        "apiName": "SecretOrder",
        "classification": "restricted",
        "markings": ["FINANCE"],
        "properties": [
            {"apiName": "orderId", "dataType": {"type": "string"}},
            {
                "apiName": "secretNote",
                "dataType": {"type": "string"},
                "classification": "confidential",
                "markings": ["LEGAL"],
            },
        ],
    }
    assert not object_allowed(_principal({Role.VIEWER}), config)
    assert object_allowed(_principal({Role.OWNER}), config)
    cleared = _principal({Role.VIEWER}, {"clearance:restricted", "FINANCE"})
    assert object_allowed(cleared, config)
    assert masked_properties(cleared, config) == frozenset({"secretNote"})
    assert masked_properties(_principal({Role.OWNER}), config) == frozenset()


def test_cell_level_markings_and_classification() -> None:
    data = {
        "orderId": "O-1",
        "publicNote": "visible",
        "secretNote": "hidden",
        "restrictedNote": "hidden",
        CELL_MARKINGS_KEY: {"secretNote": ["FINANCE"]},
        CELL_CLASSIFICATION_KEY: {"restrictedNote": "restricted"},
    }
    viewer = _principal({Role.VIEWER})
    masked, hidden = mask_cell_data(data, viewer)
    assert hidden == frozenset(
        {"secretNote", "restrictedNote", CELL_MARKINGS_KEY, CELL_CLASSIFICATION_KEY}
    )
    assert masked["publicNote"] == "visible"
    assert masked["secretNote"] == "••••"
    assert masked["restrictedNote"] == "••••"
    assert CELL_MARKINGS_KEY not in masked

    cleared = _principal({Role.VIEWER}, {"clearance:restricted", "FINANCE"})
    visible, hidden = mask_cell_data(data, cleared)
    assert hidden == frozenset({CELL_MARKINGS_KEY, CELL_CLASSIFICATION_KEY})
    assert visible["secretNote"] == "hidden"
    assert visible["restrictedNote"] == "hidden"
