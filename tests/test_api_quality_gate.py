"""API contracts for quality quarantine endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_quality_gate_service
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()
QUARANTINE_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def overrides() -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_quality_gate_service] = lambda: FakeService()


class FakeService:
    def list_quarantine(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "id": str(QUARANTINE_ID),
                "objectType": "Refund",
                "primaryKey": "RF-1",
                "data": {},
                "violations": [],
                "source": "manual",
                "status": "pending",
                "createdBy": "api-test",
                "createdAt": "2026-11-30T00:00:00+00:00",
                "resolvedAt": None,
            }
        ]

    def get_quarantine(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.list_quarantine()[0]

    def retry(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"quarantine": self.list_quarantine()[0], "object": {"id": "obj-1"}}

    def discard(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {**self.list_quarantine()[0], "status": "discarded"}


def test_quarantine_endpoints(client: TestClient) -> None:
    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/quality/quarantine")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["status"] == "pending"

    detail = client.get(
        f"/api/v1/projects/{PROJECT_ID}/quality/quarantine/{QUARANTINE_ID}"
    )
    assert detail.status_code == 200
    assert detail.json()["objectType"] == "Refund"

    retried = client.post(
        f"/api/v1/projects/{PROJECT_ID}/quality/quarantine/{QUARANTINE_ID}/retry",
        json={"note": "fixed"},
    )
    assert retried.status_code == 200
    assert retried.json()["object"]["id"] == "obj-1"

    discarded = client.post(
        f"/api/v1/projects/{PROJECT_ID}/quality/quarantine/{QUARANTINE_ID}/discard",
        json={},
    )
    assert discarded.status_code == 200
    assert discarded.json()["status"] == "discarded"
