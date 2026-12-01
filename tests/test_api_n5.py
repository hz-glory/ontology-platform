"""API contracts for N5 endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import (
    get_agent_eval_service,
    get_document_intelligence_service,
    get_principal,
)
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()
THREAD_ID = uuid.uuid4()
EXPERIMENT_ID = uuid.uuid4()
ATTACHMENT_ID = uuid.uuid4()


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
    app.dependency_overrides[get_agent_eval_service] = lambda: FakeEval()
    app.dependency_overrides[get_document_intelligence_service] = lambda: FakeDocs()


class FakeEval:
    def list_experiments(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "id": str(EXPERIMENT_ID),
                "name": "baseline",
                "suite": "retail-supply-chain",
                "summary": {"total": 5, "passed": 5, "failed": 0, "ok": True},
            }
        ]

    def run_experiment(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.list_experiments()[0]

    def get_experiment(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.list_experiments()[0]

    def compare(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"changes": [], "summary": {"fixed": 0, "regressed": 0}}


class FakeDocs:
    def index_attachment(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"attachmentId": str(ATTACHMENT_ID), "chunks": 3}

    def search(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"query": "划伤", "items": [{"score": 0.9, "text": "缺陷片段"}]}

    def list_indexed(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"attachmentId": str(ATTACHMENT_ID), "filename": "note.txt"}]


def test_eval_experiment_endpoints(client: TestClient) -> None:
    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/agent/eval/experiments")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["name"] == "baseline"

    created = client.post(
        f"/api/v1/projects/{PROJECT_ID}/agent/eval/experiments",
        json={"suite": "retail-supply-chain", "name": "run"},
    )
    assert created.status_code == 201
    assert created.json()["id"] == str(EXPERIMENT_ID)

    compared = client.post(
        f"/api/v1/projects/{PROJECT_ID}/agent/eval/experiments/{EXPERIMENT_ID}/compare",
        json={"baselineId": str(EXPERIMENT_ID)},
    )
    assert compared.status_code == 200
    assert compared.json()["summary"]["regressed"] == 0


def test_document_endpoints(client: TestClient) -> None:
    indexed = client.post(
        f"/api/v1/projects/{PROJECT_ID}/attachments/{ATTACHMENT_ID}/index", json={}
    )
    assert indexed.status_code == 200
    assert indexed.json()["chunks"] == 3

    searched = client.post(
        f"/api/v1/projects/{PROJECT_ID}/documents/search", json={"query": "划伤"}
    )
    assert searched.status_code == 200
    assert searched.json()["items"][0]["score"] == 0.9

    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/documents")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["filename"] == "note.txt"


def test_thread_lifecycle_endpoints(client: TestClient) -> None:
    from fastapi.testclient import TestClient as _TC

    assert isinstance(client, _TC)
    # The agent router is exercised by existing suites; here we only assert
    # that the new lifecycle routes are published.
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/v1/projects/{project_id}/agent/threads/{thread_id}/archive" in paths
    assert "/api/v1/projects/{project_id}/agent/threads/{thread_id}/runs" in paths
