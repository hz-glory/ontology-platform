"""API key scope mapping for the MCP builder profile (§5.13)."""

from __future__ import annotations

from odp_core.enums import Role
from odp_db.api_key_service import SCOPE_ROLES, VALID_SCOPES


def test_api_key_builder_scope_maps_to_builder_role_only() -> None:
    assert "ontology:write" in VALID_SCOPES
    assert Role.BUILDER in SCOPE_ROLES["ontology:write"]
    assert Role.OWNER not in SCOPE_ROLES["ontology:write"]
    assert Role.ADMIN not in SCOPE_ROLES["ontology:write"]
    # Read/write/data:write must not silently gain ontology draft access.
    for scope in ("read", "write", "data:write"):
        assert Role.BUILDER not in SCOPE_ROLES[scope]
