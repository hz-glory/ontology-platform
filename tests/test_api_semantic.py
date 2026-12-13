"""Semantic search API endpoint tests."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_semantic_service
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.embedding_service import (
    EmbeddingDimensionMismatch,
    ReindexReport,
    SemanticHit,
    SemanticSearchResult,
)
from odp_db.object_service import ObjectView


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal(*roles: Role) -> Principal:
    return Principal(
        subject="semantic-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset(roles),
        tenant_id=uuid.uuid4(),
    )


def _view() -> ObjectView:
    now = datetime(2026, 11, 7, 10, 0, tzinfo=UTC)
    return ObjectView(
        id=uuid.uuid4(),
        object_type="Defect",
        primary_key="DEF-1",
        title="DEF-1",
        data={"defectId": "DEF-1", "description": "表面划伤"},
        revision=1,
        deleted_at=None,
        created_at=now,
        updated_at=now,
    )


class FakeSemanticService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def stats(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
    ) -> dict[str, Any]:
        self.calls["stats"] = {
            "projectId": project_id,
            "objectType": object_type,
            "principal": principal,
        }
        return {
            "objectType": object_type,
            "provider": "mock",
            "model": "hash-384",
            "indexed": 12,
            "total": 20,
            "coverage": 0.6,
        }

    def reindex_object_type(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
    ) -> ReindexReport:
        self.calls["reindex"] = {
            "projectId": project_id,
            "objectType": object_type,
            "principal": principal,
        }
        return ReindexReport(
            object_type=object_type,
            provider="mock",
            model="hash-384",
            dimensions=384,
            indexed=20,
            total=20,
            duration_ms=123,
        )

    def search(
        self,
        project_id: uuid.UUID,
        object_type: str,
        query: str,
        principal: Principal,
        *,
        limit: int = 10,
        min_score: float = 0.0,
        mode: str = "vector",
    ) -> SemanticSearchResult:
        self.calls["search"] = {
            "projectId": project_id,
            "objectType": object_type,
            "query": query,
            "limit": limit,
            "minScore": min_score,
            "mode": mode,
        }
        return SemanticSearchResult(
            object_type=object_type,
            provider="mock",
            model="hash-384",
            dimensions=384,
            limit=limit,
            indexed=12,
            total=20,
            items=(SemanticHit(score=0.8241, view=_view()),),
        )


class FailingStatsService(FakeSemanticService):
    def stats(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
    ) -> dict[str, Any]:
        raise EmbeddingDimensionMismatch(
            expected_dimensions=64,
            stored_dimensions=384,
            object_type=object_type,
        )


def test_semantic_index_stats_endpoint(client: TestClient) -> None:
    project_id = uuid.uuid4()
    service = FakeSemanticService()
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_semantic_service] = lambda: service

    response = client.get(f"/api/v1/projects/{project_id}/semantic-index/Defect")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["objectType"] == "Defect"
    assert payload["provider"] == "mock"
    assert payload["indexed"] == 12
    assert payload["coverage"] == 0.6
    assert service.calls["stats"]["projectId"] == project_id


def test_semantic_reindex_endpoint(client: TestClient) -> None:
    project_id = uuid.uuid4()
    service = FakeSemanticService()
    app.dependency_overrides[get_principal] = lambda: _principal(Role.BUILDER)
    app.dependency_overrides[get_semantic_service] = lambda: service

    response = client.post(f"/api/v1/projects/{project_id}/semantic-index/Defect/reindex")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["objectType"] == "Defect"
    assert payload["indexed"] == 20
    assert payload["durationMs"] == 123
    assert service.calls["reindex"]["principal"].roles == frozenset({Role.BUILDER})


def test_semantic_search_endpoint_returns_hits(client: TestClient) -> None:
    project_id = uuid.uuid4()
    service = FakeSemanticService()
    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_semantic_service] = lambda: service

    response = client.post(
        f"/api/v1/projects/{project_id}/semantic-index/Defect/search",
        json={"query": "表面划伤", "limit": 3, "minScore": 0.2},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["objectType"] == "Defect"
    assert payload["total"] == 20
    assert len(payload["items"]) == 1
    hit = payload["items"][0]
    assert hit["score"] == 0.8241
    assert hit["object"]["primaryKey"] == "DEF-1"
    assert hit["object"]["data"]["description"] == "表面划伤"
    assert service.calls["search"]["query"] == "表面划伤"
    assert service.calls["search"]["limit"] == 3
    assert service.calls["search"]["minScore"] == 0.2


def test_semantic_dimension_mismatch_is_structured_error(client: TestClient) -> None:
    project_id = uuid.uuid4()
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_semantic_service] = lambda: FailingStatsService()

    response = client.get(f"/api/v1/projects/{project_id}/semantic-index/Defect")

    assert response.status_code == 409, response.text
    payload = response.json()
    assert payload["error"]["code"] == "EMBEDDING_DIMENSION_MISMATCH"
    assert {"indexedDimensions": 384} in payload["error"]["details"]


def test_semantic_search_requires_query(client: TestClient) -> None:
    project_id = uuid.uuid4()
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_semantic_service] = lambda: FakeSemanticService()

    response = client.post(
        f"/api/v1/projects/{project_id}/semantic-index/Defect/search",
        json={"query": ""},
    )

    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_semantic_routes_are_published_in_openapi(client: TestClient) -> None:
    schema = app.openapi()
    base = "/api/v1/projects/{project_id}/semantic-index/{object_type}"
    assert base in schema["paths"]
    assert "get" in schema["paths"][base]
    assert f"{base}/reindex" in schema["paths"]
    assert f"{base}/search" in schema["paths"]
