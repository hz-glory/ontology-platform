"""API surface tests for ontology export/import (E2)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_ontology_exchange_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def export(self, project_id, format):
        self.calls["export"] = format
        return "kind: Ontology\n" if format == "ossie" else "odp:X a owl:Class .\n"

    def import_content(self, project_id, format, content, principal):
        self.calls["import"] = (format, content)
        return {
            "format": format,
            "draftRevision": 3,
            "addedConcepts": ["importedConcept"],
            "addedPages": [],
            "published": False,
        }


def test_exchange_endpoints(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="exchange-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_ontology_exchange_service] = lambda: service
    base = f"/api/v1/projects/{PROJECT_ID}/ontology/exchange"
    exported = client.get(f"{base}/export", params={"format": "turtle"})
    assert exported.status_code == 200
    assert "owl:Class" in exported.text
    imported = client.post(
        f"{base}/import", json={"format": "ossie", "content": "kind: Ontology\n"}
    )
    assert imported.status_code == 200 and imported.json()["published"] is False
    assert service.calls["import"][0] == "ossie"


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/projects/{project_id}/ontology/exchange/export" in paths
