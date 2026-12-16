"""API surface tests for external config endpoints (D10)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_external_config_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.UUID("44444444-4444-4444-4444-444444444444")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def list_configs(self, project_id, principal, *, kind=None):
        return (
            {
                "id": str(uuid.uuid4()),
                "kind": "app",
                "slug": "quality-board",
                "config": {"q": 1},
                "revision": 1,
                "updatedBy": "fde",
                "updatedAt": "2026-12-16T00:00:00+00:00",
            },
        )

    def upsert_config(self, project_id, kind, slug, config, principal):
        self.calls["upsert"] = (kind, slug, config)
        return {
            "id": str(uuid.uuid4()),
            "kind": kind,
            "slug": slug,
            "config": config,
            "revision": 1,
            "updatedBy": "fde",
            "updatedAt": "2026-12-16T00:00:00+00:00",
        }

    def branch_plan(self, project_id, branch_id, principal):
        return {
            "branchId": str(branch_id),
            "branchSlug": "review",
            "collections": {"externalApps": []},
            "conflicts": [],
            "canMerge": True,
        }

    def review_branch(self, project_id, branch_id, principal):
        self.calls["review"] = branch_id
        return {**self.branch_plan(project_id, branch_id, principal), "reviewedBy": "fde"}


def test_external_config_endpoints(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="ext-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_external_config_service] = lambda: service
    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/external-configs")
    assert listed.status_code == 200 and listed.json()["items"][0]["slug"] == "quality-board"
    created = client.post(
        f"/api/v1/projects/{PROJECT_ID}/external-configs",
        json={"kind": "app", "slug": "quality-board", "config": {"q": 1}},
    )
    assert created.status_code == 200 and created.json()["revision"] == 1
    branch_id = uuid.uuid4()
    plan = client.get(f"/api/v1/projects/{PROJECT_ID}/ontology/branches/{branch_id}/external-plan")
    assert plan.status_code == 200 and plan.json()["canMerge"] is True
    reviewed = client.post(
        f"/api/v1/projects/{PROJECT_ID}/ontology/branches/{branch_id}/external-plan/review"
    )
    assert reviewed.status_code == 200 and reviewed.json()["reviewedBy"] == "fde"
    assert service.calls["review"] == branch_id


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/projects/{project_id}/external-configs" in paths
