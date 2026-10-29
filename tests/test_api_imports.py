from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_import_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.import_service import (
    ImportJobView,
    ImportNotCancellable,
    ImportPreview,
    ImportPreviewRow,
)


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal(*roles: Role) -> Principal:
    return Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset(roles),
        tenant_id=uuid.uuid4(),
    )


def _job(**overrides: Any) -> ImportJobView:
    now = datetime(2026, 10, 29, 10, 0, tzinfo=UTC)
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "project_id": uuid.uuid4(),
        "object_type": "Order",
        "status": "queued",
        "mode": "insert",
        "filename": "orders.csv",
        "file_size": 128,
        "row_count": 3,
        "mapping": {"orderId": "orderId"},
        "options": {"materializeLinks": False},
        "stats": {"totalRows": 3, "processedRows": 0, "created": 0, "updated": 0, "failed": 0},
        "error": None,
        "requested_by_subject": "api-test",
        "cancel_requested_at": None,
        "started_at": None,
        "finished_at": None,
        "expires_at": now + timedelta(days=7),
        "file_purged_at": None,
        "created_at": now,
        "updated_at": now,
    }
    values.update(overrides)
    return ImportJobView(**values)


def test_preview_requires_multipart_and_returns_sample(client: TestClient) -> None:
    captured: dict[str, Any] = {}

    class FakeService:
        def preview_import(
            self,
            project_id: uuid.UUID,
            object_type: str,
            filename: str,
            content: bytes,
            mapping: dict[str, str] | None,
            principal: Principal,
        ) -> ImportPreview:
            captured.update(
                project_id=project_id,
                object_type=object_type,
                filename=filename,
                content=content,
                mapping=mapping,
            )
            return ImportPreview(
                columns=("orderId", "orderNumber"),
                total_rows=1,
                mapping={"orderId": "orderId", "orderNumber": "orderNumber"},
                suggested_mapping={"orderId": "orderId"},
                rows=(
                    ImportPreviewRow(
                        row_number=1,
                        line_number=2,
                        values={"orderId": "O-1", "orderNumber": "ORD-1"},
                        issues=(
                            {
                                "code": "INVALID_TYPE",
                                "message": "bad quantity",
                                "column": "quantity",
                                "property": "quantity",
                            },
                        ),
                    ),
                ),
            )

    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_import_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/imports/preview",
        files={"file": ("orders.csv", b"orderId,orderNumber\nO-1,ORD-1\n", "text/csv")},
        data={"objectType": "Order", "mapping": '{"orderId": "orderId"}'},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["totalRows"] == 1
    assert payload["rows"][0]["lineNumber"] == 2
    assert payload["rows"][0]["issues"][0]["code"] == "INVALID_TYPE"
    assert captured["object_type"] == "Order"
    assert captured["mapping"] == {"orderId": "orderId"}
    assert captured["content"].startswith(b"orderId")


def test_create_import_returns_202_and_job(client: TestClient) -> None:
    captured: dict[str, Any] = {}
    job = _job(status="queued", mode="upsert")

    class FakeService:
        def create_import(
            self,
            project_id: uuid.UUID,
            object_type: str,
            filename: str,
            content: bytes,
            mapping: dict[str, str] | None,
            mode: str,
            materialize_links: bool,
            principal: Principal,
        ) -> ImportJobView:
            captured.update(
                object_type=object_type,
                filename=filename,
                mode=mode,
                materialize_links=materialize_links,
            )
            return job

    app.dependency_overrides[get_principal] = lambda: _principal(Role.BUILDER)
    app.dependency_overrides[get_import_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{job.project_id}/imports",
        files={"file": ("orders.csv", b"orderId\nO-1\n", "text/csv")},
        data={
            "objectType": "Order",
            "mode": "upsert",
            "materializeLinks": "true",
        },
    )

    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["status"] == "queued"
    assert payload["objectType"] == "Order"
    assert payload["errorCount"] == 0
    assert captured == {
        "object_type": "Order",
        "filename": "orders.csv",
        "mode": "upsert",
        "materialize_links": True,
    }


def test_invalid_mapping_json_is_rejected(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(Role.BUILDER)

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/imports/preview",
        files={"file": ("orders.csv", b"orderId\nO-1\n", "text/csv")},
        data={"objectType": "Order", "mapping": "not-json"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "IMPORT_MAPPING_INVALID"


def test_cancel_maps_finished_job_conflict(client: TestClient) -> None:
    class FakeService:
        def cancel_import(self, *args: Any, **kwargs: Any) -> ImportJobView:
            raise ImportNotCancellable("succeeded")

    app.dependency_overrides[get_principal] = lambda: _principal(Role.BUILDER)
    app.dependency_overrides[get_import_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/imports/{uuid.uuid4()}/cancel"
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IMPORT_NOT_CANCELLABLE"


def test_error_report_download_sets_csv_headers(client: TestClient) -> None:
    import_id = uuid.uuid4()

    class FakeService:
        def error_report_csv(self, *args: Any, **kwargs: Any) -> str:
            return "line_number,row_number,code\n2,1,REQUIRED\n"

    app.dependency_overrides[get_principal] = lambda: _principal(Role.BUILDER)
    app.dependency_overrides[get_import_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{uuid.uuid4()}/imports/{import_id}/errors.csv"
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert f"import-{import_id}-errors.csv" in response.headers["content-disposition"]
    assert response.text.startswith("line_number")


def test_openapi_lists_import_routes(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/v1/projects/{project_id}/imports" in paths
    assert "/api/v1/projects/{project_id}/imports/preview" in paths
    assert "/api/v1/projects/{project_id}/imports/{import_id}" in paths
    assert "/api/v1/projects/{project_id}/imports/{import_id}/cancel" in paths
    assert "/api/v1/projects/{project_id}/imports/{import_id}/errors.csv" in paths
