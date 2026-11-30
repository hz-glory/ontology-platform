"""API contracts for interface and type-group runtime endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_semantic_runtime_service
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def principal() -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )


class FakeService:
    def list_interfaces(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "apiName": "Approvable",
                "displayName": "Approvable",
                "properties": [{"apiName": "status", "dataType": {"type": "string"}}],
                "implementers": ["Refund"],
            }
        ]

    def get_interface(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "apiName": "Approvable",
            "displayName": "Approvable",
            "properties": [],
            "implementers": ["Refund"],
        }

    def interface_object_types(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"apiName": "Refund", "displayName": "Refund", "properties": []}]

    def list_type_groups(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"apiName": "commerce", "displayName": "商贸域", "objectTypes": ["Order"]}]

    def get_type_group(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"apiName": "commerce", "displayName": "商贸域", "objectTypes": ["Order"]}


@pytest.fixture(autouse=True)
def service() -> None:
    app.dependency_overrides[get_semantic_runtime_service] = lambda: FakeService()


def test_interface_endpoints(client: TestClient) -> None:
    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/interfaces")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["apiName"] == "Approvable"

    detail = client.get(f"/api/v1/projects/{PROJECT_ID}/interfaces/Approvable")
    assert detail.status_code == 200
    assert detail.json()["implementers"] == ["Refund"]

    implementers = client.get(
        f"/api/v1/projects/{PROJECT_ID}/interfaces/Approvable/object-types"
    )
    assert implementers.status_code == 200
    assert implementers.json()["items"][0]["apiName"] == "Refund"


def test_type_group_endpoints(client: TestClient) -> None:
    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/type-groups")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["objectTypes"] == ["Order"]

    detail = client.get(f"/api/v1/projects/{PROJECT_ID}/type-groups/commerce")
    assert detail.status_code == 200
    assert detail.json()["displayName"] == "商贸域"
