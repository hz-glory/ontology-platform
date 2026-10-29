"""E2 acceptance: object lifecycle, concurrency, idempotency, isolation, import, links."""

from __future__ import annotations

import csv
import io
import json
import os
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_import_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.storage import LocalObjectStorage
from odp_db.import_service import ImportService
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectRevisionConflict, ObjectService
from odp_db.session import get_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the E2 acceptance suite",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

ORDER_COLUMNS = [
    "orderId",
    "orderNumber",
    "status",
    "supplierId",
    "totalAmount",
    "createdAt",
]
SUPPLIER_COLUMNS = ["supplierId", "name", "status", "riskTier"]


@dataclass(frozen=True, slots=True)
class AcceptanceContext:
    client: TestClient
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal
    storage: LocalObjectStorage
    session_factory: sessionmaker[Session]


def _engine_or_skip() -> Engine:
    if _engine is None:  # pragma: no cover - guarded by pytestmark
        pytest.skip("set ODP_TEST_DATABASE_URL to run the E2 acceptance suite")
    return _engine


def _require_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        inspector = inspect(connection)
        for table in ("objects", "object_links", "import_jobs", "idempotency_keys"):
            if not inspector.has_table(table):
                pytest.skip("E2 migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenants(tenant_ids: list[uuid.UUID]) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        for tenant_id in tenant_ids:
            connection.execute(
                text(
                    "DELETE FROM job_queue WHERE payload->>'importJobId' IN "
                    "(SELECT id::text FROM import_jobs WHERE tenant_id = :tenant_id)"
                ),
                {"tenant_id": tenant_id},
            )
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def _create_project(slug_prefix: str) -> tuple[uuid.UUID, uuid.UUID, Principal]:
    engine = _engine_or_skip()
    tenant_id = uuid.uuid4()
    with Session(engine, expire_on_commit=False) as session:
        session.add(
            Tenant(id=tenant_id, slug=f"{slug_prefix}-{tenant_id.hex[:10]}", name=slug_prefix)
        )
        session.flush()
        project = Project(tenant_id=tenant_id, slug="retail-supply-chain", name=slug_prefix)
        session.add(project)
        session.flush()
        project_id = project.id
        session.commit()
    principal = Principal(
        subject=f"{slug_prefix}-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    return tenant_id, project_id, principal


@pytest.fixture()
def acceptance(tmp_path: Path) -> Iterator[AcceptanceContext]:
    _require_tables()
    engine = _engine_or_skip()
    session_factory = sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False, class_=Session
    )
    tenant_id, project_id, principal = _create_project("e2-accept")
    storage = LocalObjectStorage(tmp_path / "imports")

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def override_import_service() -> Iterator[ImportService]:
        session = session_factory()
        try:
            yield ImportService(session, storage=storage)
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_principal] = lambda: principal
    app.dependency_overrides[get_import_service] = override_import_service
    client = TestClient(app)
    try:
        install = client.post(
            f"/api/v1/projects/{project_id}/ontology/install-template",
            json={"template": "retail-supply-chain"},
        )
        assert install.status_code == 200, install.text
        publish = client.post(
            f"/api/v1/projects/{project_id}/ontology/draft/publish",
            headers={"If-Match": f'"{install.json()["draft"]["revision"]}"'},
        )
        assert publish.status_code == 200, publish.text

        yield AcceptanceContext(
            client=client,
            tenant_id=tenant_id,
            project_id=project_id,
            principal=principal,
            storage=storage,
            session_factory=session_factory,
        )
    finally:
        client.close()
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_principal, None)
        app.dependency_overrides.pop(get_import_service, None)
        _cleanup_tenants([tenant_id])


def _order_data(
    primary_key: str,
    number: str,
    *,
    status: str = "draft",
    supplier_id: str | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "orderId": primary_key,
        "orderNumber": number,
        "status": status,
        "totalAmount": {"amount": "120.00", "currency": "CNY"},
        "createdAt": "2026-10-29T10:00:00Z",
    }
    if supplier_id is not None:
        data["supplierId"] = supplier_id
    return data


def _supplier_data(primary_key: str, name: str) -> dict[str, Any]:
    return {
        "supplierId": primary_key,
        "name": name,
        "status": "active",
        "riskTier": "low",
    }


def _csv_bytes(columns: list[str], rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode()


def _upload(content: bytes, columns: list[str], object_type: str) -> dict[str, Any]:
    return {
        "files": {"file": ("acceptance.csv", content, "text/csv")},
        "data": {
            "objectType": object_type,
            "mapping": json.dumps({c: c for c in columns}),
            "materializeLinks": "true",
        },
    }


def _run_import(context: AcceptanceContext, import_id: str) -> dict[str, Any]:
    with context.session_factory() as session:
        ImportService(session, storage=context.storage).run_import(uuid.UUID(import_id))
    response = context.client.get(f"/api/v1/projects/{context.project_id}/imports/{import_id}")
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _objects_url(context: AcceptanceContext, object_type: str) -> str:
    return f"/api/v1/projects/{context.project_id}/objects/{object_type}"


def test_acceptance_object_lifecycle_idempotency_and_concurrency(
    acceptance: AcceptanceContext,
) -> None:
    client = acceptance.client
    base = _objects_url(acceptance, "Order")

    created = client.post(
        base,
        headers={"Idempotency-Key": "acc-create-1"},
        json={"data": _order_data("ACC-O-1", "ACC-1001")},
    )
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["revision"] == 1

    replay = client.post(
        base,
        headers={"Idempotency-Key": "acc-create-1"},
        json={"data": _order_data("ACC-O-1", "ACC-1001")},
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == first["id"]
    assert replay.json()["revision"] == 1

    conflicting = client.post(
        base,
        headers={"Idempotency-Key": "acc-create-1"},
        json={"data": _order_data("ACC-O-1", "ACC-OTHER")},
    )
    assert conflicting.status_code == 409
    assert conflicting.json()["error"]["code"] == "ACTION_ALREADY_EXECUTED"

    listed = client.get(base).json()
    assert listed["total"] == 1

    updated = client.patch(
        f"{base}/ACC-O-1",
        headers={"If-Match": '"1"', "Idempotency-Key": "acc-update-1"},
        json={"data": {"status": "submitted"}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2
    assert updated.json()["data"]["status"] == "submitted"

    stale = client.patch(
        f"{base}/ACC-O-1",
        headers={"If-Match": '"1"', "Idempotency-Key": "acc-update-stale"},
        json={"data": {"status": "fulfilled"}},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert stale.json()["error"]["details"] == [{"expectedRevision": 1, "actualRevision": 2}]

    barrier = threading.Barrier(2)

    def concurrent_update(index: int) -> str:
        with acceptance.session_factory() as session:
            service = ObjectService(session)
            barrier.wait()
            try:
                service.update_object(
                    acceptance.project_id,
                    "Order",
                    "ACC-O-1",
                    {"status": "fulfilled" if index == 0 else "cancelled"},
                    2,
                    acceptance.principal,
                    idempotency_key=f"acc-concurrent-{index}",
                )
            except ObjectRevisionConflict:
                return "conflict"
            return "ok"

    results: list[str] = []
    threads = [
        threading.Thread(target=lambda i=i: results.append(concurrent_update(i))) for i in (0, 1)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == ["conflict", "ok"]
    current = client.get(f"{base}/ACC-O-1")
    assert current.status_code == 200
    assert current.json()["revision"] == 3

    revisions = {
        event["eventType"] for event in client.get(f"{base}/ACC-O-1/audit").json()["events"]
    }
    assert {"object.created", "object.updated"} <= revisions

    archived = client.delete(
        f"{base}/ACC-O-1",
        headers={"If-Match": '"3"', "Idempotency-Key": "acc-archive-1"},
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["deletedAt"] is not None

    assert client.get(base).json()["total"] == 0
    missing = client.get(f"{base}/ACC-O-1")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "OBJECT_NOT_FOUND"
    assert client.get(f"{base}/ACC-O-1/audit").status_code == 404


def test_acceptance_cross_tenant_isolation(acceptance: AcceptanceContext) -> None:
    client = acceptance.client
    base = _objects_url(acceptance, "Order")
    created = client.post(
        base,
        headers={"Idempotency-Key": "acc-tenant-create"},
        json={"data": _order_data("ACC-T-1", "ACC-T-1001")},
    )
    assert created.status_code == 201, created.text

    other_tenant, other_project, other_principal = _create_project("e2-other")
    try:
        app.dependency_overrides[get_principal] = lambda: other_principal
        denied = client.get(_objects_url(acceptance, "Order"))
        assert denied.status_code == 404
        assert denied.json()["error"]["code"] == "PROJECT_NOT_FOUND"

        hidden = client.get(f"{base}/ACC-T-1")
        assert hidden.status_code == 404

        created_elsewhere = client.post(
            _objects_url(acceptance, "Order"),
            headers={"Idempotency-Key": "acc-other-create"},
            json={"data": _order_data("ACC-T-2", "ACC-T-1002")},
        )
        assert created_elsewhere.status_code == 404
    finally:
        app.dependency_overrides[get_principal] = lambda: acceptance.principal
        _cleanup_tenants([other_tenant])

    assert client.get(base).json()["total"] == 1


def test_acceptance_csv_partial_success_and_relationship_counts(
    acceptance: AcceptanceContext,
) -> None:
    client = acceptance.client
    supplier = client.post(
        _objects_url(acceptance, "Supplier"),
        headers={"Idempotency-Key": "acc-supplier-1"},
        json={"data": _supplier_data("ACC-S-1", "Acceptance Supplier")},
    )
    assert supplier.status_code == 201, supplier.text

    content = _csv_bytes(
        ORDER_COLUMNS,
        [
            {
                "orderId": "ACC-I-1",
                "orderNumber": "ACC-I-1001",
                "status": "draft",
                "supplierId": "ACC-S-1",
                "totalAmount": '{"amount": "10.00", "currency": "CNY"}',
                "createdAt": "2026-10-29T10:00:00Z",
            },
            {
                "orderId": "ACC-I-2",
                "orderNumber": "ACC-I-1002",
                "status": "not-a-status",
                "supplierId": "",
                "totalAmount": '{"amount": "20.00", "currency": "CNY"}',
                "createdAt": "2026-10-29T10:00:00Z",
            },
            {
                "orderId": "ACC-I-3",
                "orderNumber": "ACC-I-1003",
                "status": "submitted",
                "supplierId": "ACC-S-1",
                "totalAmount": '{"amount": "30.00", "currency": "CNY"}',
                "createdAt": "2026-10-29T10:00:00Z",
            },
        ],
    )
    upload = _upload(content, ORDER_COLUMNS, "Order")

    preview = client.post(f"/api/v1/projects/{acceptance.project_id}/imports/preview", **upload)
    assert preview.status_code == 200, preview.text
    assert preview.json()["totalRows"] == 3
    assert any(issue["code"] == "INVALID_ENUM" for issue in preview.json()["rows"][1]["issues"])

    created = client.post(f"/api/v1/projects/{acceptance.project_id}/imports", **upload)
    assert created.status_code == 202, created.text
    import_id = created.json()["id"]

    detail = _run_import(acceptance, import_id)
    assert detail["status"] == "partial"
    assert detail["stats"]["created"] == 2
    assert detail["stats"]["failed"] == 1
    assert detail["errorCount"] == 1
    assert detail["errors"][0]["rowNumber"] == 2
    assert detail["errors"][0]["lineNumber"] == 3

    report = client.get(f"/api/v1/projects/{acceptance.project_id}/imports/{import_id}/errors.csv")
    assert report.status_code == 200
    assert "INVALID_ENUM" in report.text

    orders = client.get(_objects_url(acceptance, "Order")).json()
    assert orders["total"] == 2
    assert {item["primaryKey"] for item in orders["items"]} == {"ACC-I-1", "ACC-I-3"}

    filtered = client.get(
        _objects_url(acceptance, "Order"),
        params=[("filter", "status:eq:submitted"), ("sort", "orderNumber:asc")],
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["primaryKey"] == "ACC-I-3"

    outgoing = client.get(
        f"{_objects_url(acceptance, 'Order')}/ACC-I-1/links/OrderSupplier",
        params={"direction": "outgoing"},
    ).json()
    assert outgoing["total"] == 1
    assert outgoing["links"][0]["object"]["primaryKey"] == "ACC-S-1"

    incoming = client.get(
        f"{_objects_url(acceptance, 'Supplier')}/ACC-S-1/links/OrderSupplier",
        params={"direction": "incoming"},
    ).json()
    assert incoming["total"] == 2
    assert {link["object"]["primaryKey"] for link in incoming["links"]} == {
        "ACC-I-1",
        "ACC-I-3",
    }

    audit = client.get(f"{_objects_url(acceptance, 'Order')}/ACC-I-1/audit").json()
    assert "object.imported" in {event["eventType"] for event in audit["events"]}

    guard = client.delete(
        f"{_objects_url(acceptance, 'Order')}/ACC-I-1",
        headers={"If-Match": '"1"', "Idempotency-Key": "acc-import-archive"},
    )
    assert guard.status_code == 200, guard.text
    still_counted = client.get(
        f"{_objects_url(acceptance, 'Supplier')}/ACC-S-1/links/OrderSupplier",
        params={"direction": "incoming"},
    ).json()
    # Archived objects stay in storage but drop out of live relationship reads.
    assert still_counted["total"] == 1
