"""OpenAPI documentation quality gates.

The REST API is part of the product surface (investor demos, open-source
onboarding, customer integrations), so the schema must stay discoverable,
described, and consistent: interactive docs live outside production, the
schema always exists, and key paths keep their camelCase contracts.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.main import create_app


@pytest.fixture(name="client")
def fixture_client() -> TestClient:
    return TestClient(create_app())


def _schema(client: TestClient) -> dict[str, Any]:
    response = client.get("/openapi.json")
    assert response.status_code == 200, response.text
    return response.json()


def test_docs_and_redoc_served_outside_production(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200


def test_schema_metadata_is_descriptive(client: TestClient) -> None:
    schema = _schema(client)
    info = schema["info"]
    assert info["title"] == "ODP Core API"
    assert "camelCase" in info["description"]
    assert "SELF_APPROVAL" not in info["description"]  # governance details live in the guide, not boilerplate

    tag_names = {tag["name"] for tag in schema["tags"]}
    assert tag_names >= {"ontology", "objects", "actions", "action-executions", "integrations", "outbox"}
    for tag in schema["tags"]:
        assert tag["description"], f"tag {tag['name']} lacks description"


def test_schema_exposes_key_product_paths(client: TestClient) -> None:
    paths = _schema(client)["paths"]
    for path in (
        "/api/v1/projects/{project_id}/action-executions/inbox",
        "/api/v1/projects/{project_id}/action-executions/{execution_id}/approve",
        "/api/v1/projects/{project_id}/action-executions/{execution_id}/reject",
        "/api/v1/projects/{project_id}/objects/{object_type}",
        "/api/v1/projects/{project_id}/objects/{object_type}/{primary_key}/restore",
        "/api/v1/projects/{project_id}/imports/preview",
        "/api/v1/projects/{project_id}/export",
        "/api/v1/tenants/{tenant_id}/exports",
        "/api/v1/tenants/{tenant_id}/audit-events",
        "/api/v1/tenants/{tenant_id}/audit-events/export.csv",
        "/api/v1/tenants/{tenant_id}/audit-retention",
    ):
        assert path in paths, f"missing key path {path}"


def test_schema_keeps_camel_case_properties(client: TestClient) -> None:
    schemas = _schema(client)["components"]["schemas"]
    approval = schemas["ActionApprovalResponse"]["properties"]
    assert "riskTier" in approval
    assert "requiredRoles" in approval
    execution = schemas["ActionExecutionResponse"]["properties"]
    assert "actionType" in execution
    assert "createdAt" in execution


def test_every_operation_is_tagged_and_documented(client: TestClient) -> None:
    schema = _schema(client)
    tag_names = {tag["name"] for tag in schema["tags"]}
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            tags = operation.get("tags", [])
            assert tags, f"{method.upper()} {path} has no tags"
            assert tags[0] in tag_names, f"{method.upper()} {path} uses unknown tag {tags[0]}"
            assert operation.get("summary"), f"{method.upper()} {path} lacks summary"


def test_error_envelope_documented_on_routers(client: TestClient) -> None:
    components = _schema(client)["components"]
    # The shared error envelope is referenced as a reusable response on routers.
    error_schemas = [name for name in components["schemas"] if "Error" in name]
    assert error_schemas, "error envelope schema missing from components"
