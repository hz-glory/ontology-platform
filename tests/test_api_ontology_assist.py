"""API contract for FDE-side ontology drafting."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_ontology_assist_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def suggest(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        ddl: str | None = None,
        tables: list[dict[str, Any]] | None = None,
        query_history: list[str] | None = None,
        mapping_hints: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return {"applicable": True, "sourceTables": 1, "pack": {"spec": {}}}

    def apply(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        pack: dict[str, Any],
        expected_revision: int,
        note: str | None = None,
    ) -> dict[str, Any]:
        return {"draftRevision": expected_revision + 1, "appliedBy": principal.subject}


def test_assist_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.BUILDER}),
    )
    app.dependency_overrides[get_ontology_assist_service] = lambda: FakeService()

    suggested = client.post(
        f"/api/v1/projects/{PROJECT_ID}/ontology/assist/suggest",
        json={"ddl": "CREATE TABLE x (id TEXT PRIMARY KEY);"},
    )
    assert suggested.status_code == 200
    assert suggested.json()["applicable"] is True

    applied = client.post(
        f"/api/v1/projects/{PROJECT_ID}/ontology/assist/apply",
        json={"pack": {"spec": {}}, "expectedRevision": 3},
        headers={"If-Match": '"3"'},
    )
    assert applied.status_code == 200
    assert applied.json()["draftRevision"] == 4
