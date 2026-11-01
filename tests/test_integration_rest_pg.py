"""D2 REST/JSON connector acceptance tests.

The connector talks to a real local HTTP server so request building, JSON
extraction, profiling, preview, and incremental sync are exercised end to end.
"""

from __future__ import annotations

import copy
import json
import os
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import Project, Tenant
from odp_db.ontology_service import OntologyService
from odp_db.session import get_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the REST connector suite",
)

_engine: Engine | None = (
    create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None
)


@dataclass(slots=True)
class RestSource:
    """Mutable state behind the local REST server."""

    suppliers: list[dict[str, Any]]
    fail: bool = False
    requests: list[dict[str, Any]] = field(default_factory=list)

    def reset_requests(self) -> None:
        self.requests.clear()

    def since_requests(self) -> list[dict[str, Any]]:
        return [
            request
            for request in self.requests
            if request["path"] == "/api/suppliers"
            and "since" in request["query"]
        ]


def _supplier_rows() -> list[dict[str, Any]]:
    return [
        {
            "supplier_id": "SUP-1",
            "supplier_name": "华东精工",
            "country": "CN",
            "rating": 4.6,
            "updated_at": "2026-01-01T00:00:00Z",
        },
        {
            "supplier_id": "SUP-2",
            "supplier_name": "Rheinmetall Parts",
            "country": "DE",
            "rating": 4.2,
            "updated_at": "2026-01-01T00:05:00Z",
        },
        {
            "supplier_id": "SUP-3",
            "supplier_name": "Osaka Precision",
            "country": "JP",
            "rating": 4.8,
            "updated_at": "2026-01-01T00:10:00Z",
        },
        {
            "supplier_id": "SUP-4",
            "supplier_name": "Great Lakes Casting",
            "country": "US",
            "rating": 3.9,
            "updated_at": "2026-01-01T00:15:00Z",
        },
    ]


class _RestHandler(BaseHTTPRequestHandler):
    server: _RestServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        state = self.server.state
        state.requests.append(
            {
                "path": parsed.path,
                "query": query,
                "authorization": self.headers.get("Authorization"),
                "region": self.headers.get("X-Region"),
                "dataset_header": self.headers.get("X-Dataset"),
            }
        )

        if state.fail:
            self._json(500, {"error": "upstream exploded"})
            return
        if parsed.path == "/health":
            self._json(200, {"status": "ok", "service": "mock-mes"})
            return
        if parsed.path != "/api/suppliers":
            self._json(404, {"error": "not found"})
            return

        rows = copy.deepcopy(state.suppliers)
        since = query.get("since")
        if since:
            rows = [row for row in rows if str(row["updated_at"]) > since]
        self._json(200, {"data": {"items": rows}, "total": len(rows)})

    def _json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _RestServer(ThreadingHTTPServer):
    state: RestSource

    def __init__(self, address: tuple[str, int], state: RestSource) -> None:
        super().__init__(address, _RestHandler)
        self.state = state


@dataclass(frozen=True, slots=True)
class RestContext:
    client: TestClient
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    connection_id: str
    dataset_id: str
    mapping_id: str
    base_url: str
    source: RestSource


def _engine_or_skip() -> Engine:
    if _engine is None:  # pragma: no cover - guarded by pytestmark
        pytest.skip("set ODP_TEST_DATABASE_URL to run the REST connector suite")
    return _engine


def _require_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        tables = set(
            connection.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
            ).scalars()
        )
    if not {"connections", "datasets", "object_mappings", "sync_runs"} <= tables:
        pytest.skip("integration migrations are not applied to ODP_TEST_DATABASE_URL")


def _principal(tenant_id: uuid.UUID) -> Principal:
    return Principal(
        subject="d2-rest-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )


def _supplier_pack() -> dict[str, Any]:
    return {
        "apiVersion": "odp/v1alpha1",
        "kind": "OntologyPack",
        "metadata": {
            "name": "rest-supplier-test",
            "version": "0.1.0",
            "layer": "L1",
            "tenant": "*",
            "industry": "manufacturing",
        },
        "spec": {
            "objectTypes": [
                {
                    "apiName": "Supplier",
                    "displayName": "Supplier",
                    "pluralDisplayName": "Suppliers",
                    "status": "active",
                    "primaryKey": "supplierId",
                    "titleKey": "supplierName",
                    "properties": [
                        {
                            "apiName": "supplierId",
                            "displayName": "Supplier ID",
                            "dataType": {"type": "string"},
                            "required": True,
                        },
                        {
                            "apiName": "supplierName",
                            "displayName": "Supplier name",
                            "dataType": {"type": "string"},
                            "required": True,
                        },
                        {
                            "apiName": "country",
                            "displayName": "Country",
                            "dataType": {"type": "string"},
                        },
                        {
                            "apiName": "rating",
                            "displayName": "Rating",
                            "dataType": {"type": "double"},
                        },
                        {
                            "apiName": "updatedAt",
                            "displayName": "Updated at",
                            "dataType": {"type": "timestamp"},
                        },
                    ],
                }
            ]
        },
    }


def _mapping_body(dataset_id: str) -> dict[str, Any]:
    return {
        "name": "CRM supplier sync",
        "objectType": "Supplier",
        "datasetId": dataset_id,
        "mode": "incremental",
        "keyColumn": "supplier_id",
        "watermarkColumn": "updated_at",
        "properties": [
            {"propertyName": "supplierId", "columnName": "supplier_id"},
            {"propertyName": "supplierName", "columnName": "supplier_name"},
            {"propertyName": "country", "columnName": "country"},
            {"propertyName": "rating", "columnName": "rating"},
            {"propertyName": "updatedAt", "columnName": "updated_at"},
        ],
    }


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


@pytest.fixture()
def rest_context() -> Iterator[RestContext]:
    _require_tables()
    engine = _engine_or_skip()
    session_factory = sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False, class_=Session
    )
    state = RestSource(suppliers=_supplier_rows())
    server = _RestServer(("127.0.0.1", 0), state)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base_url = f"http://{host}:{port}"

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    owner = _principal(tenant_id)

    with session_factory() as session:
        session.add(
            Tenant(id=tenant_id, slug=f"d2-rest-{tenant_id.hex[:10]}", name="D2 REST")
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"rest-{tenant_id.hex[:8]}",
                name="REST Supplier",
            )
        )
        session.commit()

    with session_factory() as session:
        ontology = OntologyService(session)
        draft = ontology.import_pack(project_id, _supplier_pack(), None, owner)
        ontology.publish(project_id, draft.revision, owner)

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_principal] = lambda: owner
    client = TestClient(app)
    try:
        connection = client.post(
            f"/api/v1/projects/{project_id}/connections",
            json={
                "name": "CRM REST",
                "type": "rest",
                "config": {
                    "baseUrl": base_url,
                    "testPath": "/health",
                    "headers": {
                        "Authorization": "Bearer demo-token",
                        "X-Region": "APAC",
                    },
                    "timeoutSeconds": 5,
                },
            },
        )
        assert connection.status_code == 201, connection.text
        connection_id = connection.json()["id"]

        dataset = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            json={
                "connectionId": connection_id,
                "name": "CRM suppliers",
                "kind": "api",
                "physicalRef": "/api/suppliers",
                "config": {
                    "recordsPath": "data.items",
                    "params": {"region": "APAC"},
                    "primaryKey": "supplier_id",
                    "watermarkParam": "since",
                    "headers": {"X-Dataset": "suppliers"},
                },
            },
        )
        assert dataset.status_code == 201, dataset.text
        dataset_id = dataset.json()["id"]

        profile = client.post(f"/api/v1/projects/{project_id}/datasets/{dataset_id}/profile")
        assert profile.status_code == 200, profile.text

        mapping = client.post(
            f"/api/v1/projects/{project_id}/object-mappings",
            json=_mapping_body(dataset_id),
        )
        assert mapping.status_code == 201, mapping.text
        mapping_id = mapping.json()["id"]

        yield RestContext(
            client=client,
            tenant_id=tenant_id,
            project_id=project_id,
            connection_id=connection_id,
            dataset_id=dataset_id,
            mapping_id=mapping_id,
            base_url=base_url,
            source=state,
        )
    finally:
        client.close()
        app.dependency_overrides.clear()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        _cleanup_tenant(tenant_id)


def _sync(client: TestClient, project_id: uuid.UUID, mapping_id: str, mode: str) -> Any:
    return client.post(
        f"/api/v1/projects/{project_id}/object-mappings/{mapping_id}/sync",
        json={"mode": mode},
    )


def test_rest_connection_profile_preview_and_sync(rest_context: RestContext) -> None:
    client = rest_context.client
    base = f"/api/v1/projects/{rest_context.project_id}"

    connection = client.get(f"{base}/connections/{rest_context.connection_id}")
    assert connection.status_code == 200, connection.text
    config = connection.json()["config"]
    assert config["baseUrl"] == rest_context.base_url
    assert config["headers"]["Authorization"] == "***"
    assert config["headers"]["X-Region"] == "APAC"

    tested = client.post(
        f"{base}/connections/{rest_context.connection_id}/test"
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["status"] == "active"
    assert tested.json()["lastError"] is None
    assert rest_context.source.requests[-1]["path"] == "/health"
    assert rest_context.source.requests[-1]["authorization"] == "Bearer demo-token"

    profiled = client.post(f"{base}/datasets/{rest_context.dataset_id}/profile")
    assert profiled.status_code == 200, profiled.text
    body = profiled.json()
    assert body["rowCount"] == 4
    columns = {column["name"]: column for column in body["columns"]}
    assert list(columns) == [
        "supplier_id",
        "supplier_name",
        "country",
        "rating",
        "updated_at",
    ]
    assert columns["supplier_id"]["isPrimaryKey"] is True
    assert columns["rating"]["dataType"] == "number"
    assert columns["updated_at"]["dataType"] == "timestamp"
    assert columns["supplier_name"]["sampleValues"][0] == "华东精工"
    profile_request = rest_context.source.requests[-1]
    assert profile_request["query"] == {"region": "APAC"}
    assert profile_request["region"] == "APAC"
    assert profile_request["dataset_header"] == "suppliers"

    validation = client.post(f"{base}/object-mappings/{rest_context.mapping_id}/validate")
    assert validation.status_code == 200, validation.text
    assert validation.json()["ok"] is True

    preview = client.post(
        f"{base}/object-mappings/{rest_context.mapping_id}/preview",
        params={"limit": 10},
    )
    assert preview.status_code == 200, preview.text
    rows = preview.json()["rows"]
    assert [row["primaryKey"] for row in rows] == ["SUP-1", "SUP-2", "SUP-3", "SUP-4"]
    assert rows[0]["data"]["supplierName"] == "华东精工"
    assert rows[0]["data"]["country"] == "CN"
    assert all(not row["issues"] for row in rows)

    synced = _sync(
        client,
        rest_context.project_id,
        rest_context.mapping_id,
        "incremental",
    )
    assert synced.status_code == 200, synced.text
    assert synced.json()["status"] == "succeeded"
    assert synced.json()["stats"]["read"] == 4
    assert synced.json()["stats"]["created"] == 4
    assert synced.json()["stats"]["errors"] == 0
    assert synced.json()["watermarkAfter"] == "2026-01-01T00:15:00+00:00"

    objects = client.get(f"{base}/objects/Supplier")
    assert objects.status_code == 200, objects.text
    assert objects.json()["total"] == 4
    supplier = client.get(f"{base}/objects/Supplier/SUP-1")
    assert supplier.status_code == 200, supplier.text
    assert supplier.json()["data"]["supplierName"] == "华东精工"
    assert supplier.json()["data"]["rating"] == 4.6

    rest_context.source.reset_requests()
    rest_context.source.suppliers[0]["supplier_name"] = "华东精工（更新）"
    rest_context.source.suppliers[0]["updated_at"] = "2026-01-02T00:00:00Z"
    rest_context.source.suppliers.append(
        {
            "supplier_id": "SUP-5",
            "supplier_name": "São Paulo Components",
            "country": "BR",
            "rating": 4.1,
            "updated_at": "2026-01-02T00:01:00Z",
        }
    )

    incremental = _sync(
        client,
        rest_context.project_id,
        rest_context.mapping_id,
        "incremental",
    )
    assert incremental.status_code == 200, incremental.text
    assert incremental.json()["status"] == "succeeded"
    assert incremental.json()["watermarkBefore"] == "2026-01-01T00:15:00+00:00"
    assert incremental.json()["stats"]["read"] == 2
    assert incremental.json()["stats"]["created"] == 1
    assert incremental.json()["stats"]["updated"] == 1
    assert incremental.json()["watermarkAfter"] == "2026-01-02T00:01:00+00:00"

    since_requests = rest_context.source.since_requests()
    assert since_requests
    assert since_requests[-1]["query"]["since"] == "2026-01-01T00:15:00+00:00"

    updated = client.get(f"{base}/objects/Supplier/SUP-1")
    assert updated.json()["revision"] == 2
    assert updated.json()["data"]["supplierName"] == "华东精工（更新）"
    assert client.get(f"{base}/objects/Supplier/SUP-5").status_code == 200
    assert client.get(f"{base}/objects/Supplier").json()["total"] == 5

    unchanged = _sync(
        client,
        rest_context.project_id,
        rest_context.mapping_id,
        "full",
    )
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["stats"]["created"] == 0
    assert unchanged.json()["stats"]["updated"] == 0
    assert unchanged.json()["stats"]["skipped"] == 5
    assert client.get(f"{base}/objects/Supplier/SUP-1").json()["revision"] == 2


def test_rest_profile_and_sync_failures_are_reported(rest_context: RestContext) -> None:
    client = rest_context.client
    base = f"/api/v1/projects/{rest_context.project_id}"

    rest_context.source.fail = True

    failed_profile = client.post(f"{base}/datasets/{rest_context.dataset_id}/profile")
    assert failed_profile.status_code == 422, failed_profile.text
    assert failed_profile.json()["error"]["code"] == "DATASET_PROFILE_FAILED"
    assert "HTTP 500" in failed_profile.json()["error"]["details"][0]["reason"]
    dataset = client.get(f"{base}/datasets/{rest_context.dataset_id}")
    assert dataset.json()["status"] == "error"
    assert "HTTP 500" in dataset.json()["lastError"]

    failed_sync = _sync(
        client,
        rest_context.project_id,
        rest_context.mapping_id,
        "full",
    )
    assert failed_sync.status_code == 422, failed_sync.text
    assert failed_sync.json()["error"]["code"] == "SYNC_FAILED"
    details = failed_sync.json()["error"]["details"][0]
    assert "HTTP 500" in details["reason"]
    runs = client.get(
        f"{base}/object-mappings/{rest_context.mapping_id}/runs"
    ).json()["items"]
    assert runs[0]["status"] == "failed"
    assert "HTTP 500" in runs[0]["error"]

    tested = client.post(f"{base}/connections/{rest_context.connection_id}/test")
    assert tested.status_code == 422, tested.text
    assert tested.json()["error"]["code"] == "CONNECTION_TEST_FAILED"
    connection = client.get(f"{base}/connections/{rest_context.connection_id}")
    assert connection.json()["status"] == "error"
    assert "HTTP 500" in connection.json()["lastError"]

    rest_context.source.fail = False
    recovered = client.post(f"{base}/connections/{rest_context.connection_id}/test")
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["status"] == "active"

    synced = _sync(
        client,
        rest_context.project_id,
        rest_context.mapping_id,
        "full",
    )
    assert synced.status_code == 200, synced.text
    assert synced.json()["stats"]["created"] == 4


def test_rest_dataset_requires_api_kind_and_ref(rest_context: RestContext) -> None:
    client = rest_context.client
    base = f"/api/v1/projects/{rest_context.project_id}"

    wrong_kind = client.post(
        f"{base}/datasets",
        json={
            "connectionId": rest_context.connection_id,
            "name": "Wrong kind",
            "kind": "table",
            "physicalRef": "/api/suppliers",
        },
    )
    assert wrong_kind.status_code == 422, wrong_kind.text
    assert wrong_kind.json()["error"]["details"][0]["code"] == "INVALID_DATASET_KIND"

    wrong_ref = client.post(
        f"{base}/datasets",
        json={
            "connectionId": rest_context.connection_id,
            "name": "Wrong ref",
            "kind": "api",
            "physicalRef": "has a space",
        },
    )
    assert wrong_ref.status_code == 422, wrong_ref.text
    assert wrong_ref.json()["error"]["details"][0]["code"] == "INVALID_PHYSICAL_REF"

    csv_connection = client.post(
        f"{base}/connections",
        json={"name": "CSV drop", "type": "csv", "config": {}},
    )
    assert csv_connection.status_code == 201, csv_connection.text
    csv_dataset = client.post(
        f"{base}/datasets",
        json={
            "connectionId": csv_connection.json()["id"],
            "name": "CSV suppliers",
            "kind": "file",
            "physicalRef": "suppliers.csv",
        },
    )
    assert csv_dataset.status_code == 422, csv_dataset.text
    assert (
        csv_dataset.json()["error"]["details"][0]["code"]
        == "INVALID_CONNECTION_CONFIG"
    )
