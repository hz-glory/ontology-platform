"""API surface tests for governed knowledge pages (E1)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_knowledge_page_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.UUID("99999999-9999-9999-9999-999999999999")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def _view(self) -> dict[str, Any]:
        return {
            "apiName": "revenueDefinition",
            "displayName": "Revenue definition",
            "body": "Net revenue excludes refunds.",
            "synonyms": ["NRR"],
            "source": "finance",
            "sourceRefs": ["Order.totalAmount"],
            "status": "certified",
            "certifiedBy": "finance-steward",
        }

    def list_pages(self, project_id, principal, *, include_drafts=False):
        return (self._view(),)

    def search(self, project_id, query, principal, *, limit=10):
        self.calls["search"] = query
        return [{**self._view(), "score": 3}]

    def create_page(self, project_id, **kwargs):
        self.calls["create"] = kwargs
        return {**self._view(), "status": "draft", "certifiedBy": None}

    def submit_feedback(self, project_id, api_name, useful, note, principal):
        self.calls["feedback"] = (api_name, useful)
        return {"apiName": api_name, "feedback": {"useful": 1, "not_useful": 0}}

    def certify_page(self, project_id, api_name, principal):
        self.calls["certify"] = api_name
        return self._view()


def test_knowledge_page_endpoints(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="kp-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_knowledge_page_service] = lambda: service
    base = f"/api/v1/projects/{PROJECT_ID}/knowledge-pages"
    listed = client.get(base)
    assert listed.status_code == 200 and listed.json()["items"][0]["apiName"] == "revenueDefinition"
    searched = client.get(base, params={"query": "net revenue"})
    assert searched.status_code == 200 and service.calls["search"] == "net revenue"
    created = client.post(
        base,
        json={
            "api_name": "newDefinition",
            "display_name": "New definition",
            "body": "Body",
        },
    )
    assert created.status_code == 200 and created.json()["status"] == "draft"
    feedback = client.post(f"{base}/revenueDefinition/feedback", json={"useful": True})
    assert feedback.status_code == 200 and feedback.json()["feedback"]["useful"] == 1
    certified = client.post(f"{base}/revenueDefinition/certify")
    assert certified.status_code == 200 and service.calls["certify"] == "revenueDefinition"


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/projects/{project_id}/knowledge-pages" in paths
