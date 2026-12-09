"""Classification and markings decisions (R4 CBAC)."""

from __future__ import annotations

import uuid

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import classification_allowed, masked_properties, object_allowed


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
