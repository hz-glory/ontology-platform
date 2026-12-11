"""API contracts for ontology branches and action reverts."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import (
    get_ontology_branch_service,
    get_principal,
    get_revert_service,
)
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()
BRANCH_ID = uuid.uuid4()
EXECUTION_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def principal() -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )


class FakeBranchService:
    def list_branches(self, project_id: uuid.UUID, principal: Any) -> list[dict[str, Any]]:
        return [
            {
                "id": str(BRANCH_ID),
                "name": "Feature",
                "slug": "feature",
                "baseVersion": 1,
                "revision": 1,
                "status": "active",
            }
        ]

    def create_branch(
        self,
        project_id: uuid.UUID,
        name: str,
        principal: Any,
        *,
        from_version: int | None = None,
    ) -> dict[str, Any]:
        return {"id": str(BRANCH_ID), "name": name, "slug": "feature", "baseVersion": 1}

    def get_branch(self, project_id: uuid.UUID, branch_id: uuid.UUID, principal: Any) -> dict[str, Any]:
        return {"id": str(branch_id), "status": "active"}

    def get_draft(self, project_id: uuid.UUID, branch_id: uuid.UUID, principal: Any) -> dict[str, Any]:
        return {"id": str(branch_id), "revision": 1, "schema": {}}

    def put_draft(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"id": str(BRANCH_ID), "revision": 2}

    def plan_merge(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "strategy": "safe",
            "canMerge": True,
            "conflicts": [],
            "branchDiff": {"summary": {"total": 1}},
            "mainDiff": {"summary": {"total": 0}},
        }

    def merge(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "branch": {"id": str(BRANCH_ID), "status": "merged"},
            "mainVersion": 3,
            "mainRevision": 4,
            "strategy": "safe",
            "diff": {},
        }

    def discard_branch(self, *args: Any, **kwargs: Any) -> None:
        return None

    def global_plan(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "branchId": str(BRANCH_ID),
            "branchRevision": 1,
            "canMerge": True,
            "collections": {
                "objectTypes": [
                    {"collection": "objectTypes", "apiName": "Order", "status": "branch_added"}
                ]
            },
            "conflicts": [],
        }

    def approve_protected_merge(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "branchId": str(BRANCH_ID),
            "branchRevision": 1,
            "reviewed": ["ordersProtected"],
            "reviewer": "api-test",
        }


class FakeRevertService:
    def build_plan(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "executionId": str(EXECUTION_ID),
            "objects": [{"action": "update", "objectType": "Shipment", "primaryKey": "SH-1"}],
            "links": [],
            "conflicts": [],
            "canRevert": True,
        }

    def revert(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "id": str(uuid.uuid4()),
            "actionType": "system:revert",
            "actionVersion": 1,
            "status": "succeeded",
            "parameters": {"originalExecutionId": str(EXECUTION_ID)},
            "result": {"objects": []},
            "auditEventIds": [],
            "requestedBy": "api-test",
            "createdAt": "2026-11-29T00:00:00+00:00",
            "updatedAt": "2026-11-29T00:00:00+00:00",
            "revertsExecutionId": str(EXECUTION_ID),
        }


def test_branch_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_ontology_branch_service] = lambda: FakeBranchService()

    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/ontology/branches")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["slug"] == "feature"

    created = client.post(
        f"/api/v1/projects/{PROJECT_ID}/ontology/branches",
        json={"name": "Feature"},
    )
    assert created.status_code == 201
    assert created.json()["name"] == "Feature"

    plan = client.get(
        f"/api/v1/projects/{PROJECT_ID}/ontology/branches/{BRANCH_ID}/merge-plan"
    )
    assert plan.status_code == 200
    assert plan.json()["canMerge"] is True

    merged = client.post(
        f"/api/v1/projects/{PROJECT_ID}/ontology/branches/{BRANCH_ID}/merge",
        headers={"If-Match": "1"},
        json={"strategy": "safe"},
    )
    assert merged.status_code == 200
    assert merged.json()["mainVersion"] == 3
    assert merged.headers["etag"] == '"4"'

    deleted = client.delete(
        f"/api/v1/projects/{PROJECT_ID}/ontology/branches/{BRANCH_ID}"
    )
    assert deleted.status_code == 204


def test_revert_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_revert_service] = lambda: FakeRevertService()

    plan = client.get(
        f"/api/v1/projects/{PROJECT_ID}/action-executions/{EXECUTION_ID}/revert-plan"
    )
    assert plan.status_code == 200
    assert plan.json()["canRevert"] is True

    reverted = client.post(
        f"/api/v1/projects/{PROJECT_ID}/action-executions/{EXECUTION_ID}/revert",
        headers={"Idempotency-Key": "rv-api"},
        json={"reason": "mistake"},
    )
    assert reverted.status_code == 200
    assert reverted.json()["actionType"] == "system:revert"
    assert reverted.json()["revertsExecutionId"] == str(EXECUTION_ID)


def test_branch_global_plan_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_ontology_branch_service] = lambda: FakeBranchService()
    response = client.get(
        f"/api/v1/projects/{PROJECT_ID}/ontology/branches/{BRANCH_ID}/global-plan"
    )
    assert response.status_code == 200
    assert response.json()["canMerge"] is True
    assert "objectTypes" in response.json()["collections"]


def test_branch_protected_review_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_ontology_branch_service] = lambda: FakeBranchService()
    response = client.post(
        f"/api/v1/projects/{PROJECT_ID}/ontology/branches/{BRANCH_ID}/protected-review"
    )
    assert response.status_code == 200
    assert response.json()["reviewed"] == ["ordersProtected"]


def test_revert_requires_idempotency_key(client: TestClient) -> None:
    app.dependency_overrides[get_revert_service] = lambda: FakeRevertService()

    response = client.post(
        f"/api/v1/projects/{PROJECT_ID}/action-executions/{EXECUTION_ID}/revert",
        json={},
    )
    assert response.status_code == 400
