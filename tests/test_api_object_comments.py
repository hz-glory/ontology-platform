"""API surface tests for object comments and inline edit (D6)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import (
    get_object_comment_service,
    get_object_inline_edit_service,
    get_principal,
)
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.object_comment_service import ObjectCommentView
from odp_db.object_service import ObjectView

PROJECT_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="comments-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def _view() -> ObjectView:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    return ObjectView(
        id=uuid.uuid4(),
        object_type="Defect",
        primary_key="DEF-1",
        title="DEF-1",
        data={"defectId": "DEF-1", "description": "surface scratch"},
        revision=1,
        deleted_at=None,
        created_at=now,
        updated_at=now,
    )


def _comment() -> ObjectCommentView:
    return ObjectCommentView(
        id=uuid.uuid4(),
        object_type="Defect",
        primary_key="DEF-1",
        author_id=None,
        author_name="comments-api-test",
        body="@alice please review",
        mentions=("alice",),
        created_at=datetime(2026, 12, 15, 10, 0, tzinfo=UTC),
    )


class FakeCommentService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def list_comments(self, project_id, object_type, primary_key, principal, **kwargs):
        self.calls["list"] = (project_id, object_type, primary_key)
        return (_comment(),)

    def create_comment(self, project_id, object_type, primary_key, body, mentions, principal):
        self.calls["create"] = (project_id, object_type, primary_key, body, mentions)
        return _comment()

    def count_for_objects(self, project_id, object_type, primary_keys, principal):
        self.calls["counts"] = (project_id, object_type, primary_keys)
        return {"DEF-1": 1}


class FakeInlineEditService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def inline_edit(self, project_id, object_type, primary_key, **kwargs):
        self.calls["edit"] = (project_id, object_type, primary_key, kwargs)
        view = _view()
        view.data["description"] = kwargs["value"]
        return {
            "action": kwargs["action"],
            "executionId": uuid.uuid4(),
            "status": "succeeded",
            "object": view.to_dict(),
        }


def test_comment_endpoints_and_inline_edit(client: TestClient) -> None:
    comments = FakeCommentService()
    inline = FakeInlineEditService()
    principal = _principal()
    app.dependency_overrides[get_principal] = lambda: principal
    app.dependency_overrides[get_object_comment_service] = lambda: comments
    app.dependency_overrides[get_object_inline_edit_service] = lambda: inline

    base = f"/api/v1/projects/{PROJECT_ID}/objects/Defect/DEF-1"
    listed = client.get(f"{base}/comments")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["body"] == "@alice please review"
    created = client.post(
        f"{base}/comments", json={"body": "@alice please review", "mentions": []}
    )
    assert created.status_code == 200 and created.json()["mentions"] == ["alice"]
    counts = client.post(
        f"/api/v1/projects/{PROJECT_ID}/objects/Defect/comment-counts",
        json={"primary_keys": ["DEF-1"]},
    )
    assert counts.status_code == 200 and counts.json()["counts"] == {"DEF-1": 1}

    edited = client.post(
        f"{base}/inline-edit",
        json={
            "action": "EditDefectDescription",
            "property": "description",
            "value": "new description",
            "idempotency_key": "inline-1",
        },
    )
    assert edited.status_code == 200
    assert edited.json()["object"]["data"]["description"] == "new description"
    assert inline.calls["edit"][3]["idempotency_key"] == "inline-1"


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    schema = app.openapi()
    paths = schema["paths"]
    assert "/api/v1/projects/{project_id}/objects/{object_type}/{primary_key}/comments" in paths
    assert "/api/v1/projects/{project_id}/objects/{object_type}/{primary_key}/inline-edit" in paths
