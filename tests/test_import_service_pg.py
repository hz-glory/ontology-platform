from __future__ import annotations

import csv
import io
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.storage import LocalObjectStorage
from odp_db.import_service import (
    ImportMappingInvalid,
    ImportNotCancellable,
    ImportService,
)
from odp_db.models import (
    AuditEvent,
    ImportJob,
    ImportJobError,
    ObjectLink,
    ObjectRecord,
    OutboxEvent,
    Project,
    Tenant,
)
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService, ProjectNotFound

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL import service tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class ProjectContext:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal
    storage: LocalObjectStorage


def _engine_or_skip() -> Engine:
    assert _engine is not None
    return _engine


def _session() -> Session:
    return Session(_engine_or_skip(), expire_on_commit=False)


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM job_queue WHERE payload->>'importJobId' IN "
                "(SELECT id::text FROM import_jobs WHERE tenant_id = :tenant_id)"
            ),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )


def _require_import_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        if not inspect(connection).has_table("import_jobs"):
            pytest.skip("import migrations are not applied to ODP_TEST_DATABASE_URL")


def _publish_template(project_id: uuid.UUID, principal: Principal) -> None:
    with _session() as session:
        service = OntologyService(session)
        install = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, install.draft.revision, principal)


@pytest.fixture()
def project_context(tmp_path: Path) -> Iterator[ProjectContext]:
    _require_import_tables()

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"imp-{tenant_id.hex[:12]}",
                name="Import Test Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"imp-{project_id.hex[:12]}",
                name="Import Test Project",
            )
        )
        session.commit()

    principal = Principal(
        subject="import-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    _publish_template(project_id, principal)
    storage = LocalObjectStorage(tmp_path / "imports")
    try:
        yield ProjectContext(
            tenant_id=tenant_id,
            project_id=project_id,
            principal=principal,
            storage=storage,
        )
    finally:
        _cleanup_tenant(tenant_id)


def _csv(rows: list[dict[str, str]], columns: list[str]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode()


def _order_row(
    primary_key: str,
    number: str,
    *,
    status: str = "draft",
    supplier_id: str = "",
) -> dict[str, str]:
    return {
        "orderId": primary_key,
        "orderNumber": number,
        "status": status,
        "supplierId": supplier_id,
        "totalAmount": '{"amount": "120.00", "currency": "CNY"}',
        "createdAt": "2026-10-29T10:00:00Z",
    }


def _supplier_row(primary_key: str, name: str) -> dict[str, str]:
    return {
        "supplierId": primary_key,
        "name": name,
        "status": "active",
        "riskTier": "low",
    }


def _create_order(
    context: ProjectContext,
    primary_key: str,
    number: str,
    *,
    supplier_id: str = "",
    status: str = "draft",
) -> Any:
    with _session() as session:
        return ObjectService(session).create_object(
            context.project_id,
            "Order",
            {
                "orderId": primary_key,
                "orderNumber": number,
                "status": status,
                "supplierId": supplier_id,
                "totalAmount": {"amount": "120.00", "currency": "CNY"},
                "createdAt": "2026-10-29T10:00:00Z",
            },
            context.principal,
            idempotency_key=f"seed-order-{primary_key}",
        )


def _create_supplier(context: ProjectContext, primary_key: str) -> Any:
    with _session() as session:
        return ObjectService(session).create_object(
            context.project_id,
            "Supplier",
            _supplier_row(primary_key, f"Supplier {primary_key}"),
            context.principal,
            idempotency_key=f"seed-supplier-{primary_key}",
        )


def _create_job(
    context: ProjectContext,
    content: bytes,
    *,
    mapping: dict[str, str],
    mode: str = "insert",
    materialize_links: bool = False,
) -> uuid.UUID:
    with _session() as session:
        job = ImportService(session, storage=context.storage).create_import(
            context.project_id,
            "Order",
            "orders.csv",
            content,
            mapping,
            mode,  # type: ignore[arg-type]
            materialize_links,
            context.principal,
        )
        return job.id


def _run(context: ProjectContext, import_id: uuid.UUID) -> Any:
    with _session() as session:
        service = ImportService(session, storage=context.storage)
        service.run_import(import_id)
        return service.get_import(context.project_id, import_id, context.principal)


def test_preview_and_partial_insert_with_row_errors(
    project_context: ProjectContext,
) -> None:
    columns = ["orderId", "orderNumber", "status", "supplierId", "totalAmount", "createdAt"]
    content = _csv(
        [
            _order_row("O-1", "ORD-1001"),
            _order_row("O-2", "ORD-1002", status="nope"),
            _order_row("O-1", "ORD-1003"),
        ],
        columns,
    )
    mapping = {
        "orderId": "orderId",
        "orderNumber": "orderNumber",
        "status": "status",
        "supplierId": "supplierId",
        "totalAmount": "totalAmount",
        "createdAt": "createdAt",
    }

    with _session() as session:
        preview = ImportService(session, storage=project_context.storage).preview_import(
            project_context.project_id,
            "Order",
            "orders.csv",
            content,
            mapping,
            project_context.principal,
        )
    assert preview.total_rows == 3
    assert preview.mapping == mapping
    assert preview.rows[0].values["orderId"] == "O-1"
    assert any(issue["code"] == "INVALID_ENUM" for issue in preview.rows[1].issues)

    import_id = _create_job(project_context, content, mapping=mapping)
    job = _run(project_context, import_id)

    assert job.status == "partial"
    assert job.row_count == 3
    assert job.stats["created"] == 1
    assert job.stats["failed"] == 2
    assert job.stats["processedRows"] == 3
    assert job.error_count == 2
    assert [(error.row_number, error.line_number) for error in job.errors] == [(2, 3), (3, 4)]
    assert {error.code for error in job.errors} == {"INVALID_ENUM", "OBJECT_ALREADY_EXISTS"}

    with _session() as session:
        record = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.primary_key == "O-1",
            )
        )
        assert record is not None
        assert record.title == "ORD-1001"
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.event_type == "object.imported",
                )
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(
                    OutboxEvent.project_id == project_context.project_id,
                    OutboxEvent.topic == "object.imported",
                )
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(ImportJobError)
                .where(ImportJobError.import_job_id == import_id)
            )
            == 2
        )

    with _session() as session:
        report = ImportService(session, storage=project_context.storage).error_report_csv(
            project_context.project_id, import_id, project_context.principal
        )
    assert "INVALID_ENUM" in report
    assert "OBJECT_ALREADY_EXISTS" in report


def test_upsert_updates_title_revision_and_audit(project_context: ProjectContext) -> None:
    _create_order(project_context, "O-1", "ORD-1001")
    columns = ["orderId", "orderNumber", "status", "supplierId", "totalAmount", "createdAt"]
    content = _csv([_order_row("O-1", "ORD-2000", status="submitted")], columns)
    mapping = {column: column for column in columns}

    import_id = _create_job(project_context, content, mapping=mapping, mode="upsert")
    job = _run(project_context, import_id)

    assert job.status == "succeeded"
    assert job.stats["updated"] == 1
    with _session() as session:
        record = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.primary_key == "O-1",
            )
        )
        assert record is not None
        assert record.revision == 2
        assert record.title == "ORD-2000"
        assert record.data["status"] == "submitted"
        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == project_context.project_id,
                AuditEvent.event_type == "object.imported",
            )
        )
        assert event is not None
        assert event.before is not None
        assert event.before["data"]["orderNumber"] == "ORD-1001"
        assert event.after is not None
        assert event.after["data"]["orderNumber"] == "ORD-2000"
        assert event.event_metadata is not None
        assert event.event_metadata["rowNumber"] == 1


def test_upsert_reuses_insert_defaults_and_required_values(
    project_context: ProjectContext,
) -> None:
    columns = ["orderId", "orderNumber", "status", "supplierId", "totalAmount", "createdAt"]
    mapping = {column: column for column in columns}
    first = _csv([_order_row("O-1", "ORD-1001")], columns)
    _run(project_context, _create_job(project_context, first, mapping=mapping, mode="upsert"))

    partial = _csv(
        [
            {
                "orderId": "O-1",
                "orderNumber": "ORD-1002",
                "status": "",
                "supplierId": "",
                "totalAmount": "",
                "createdAt": "",
            }
        ],
        columns,
    )
    job = _run(
        project_context,
        _create_job(project_context, partial, mapping=mapping, mode="upsert"),
    )

    assert job.status == "succeeded"
    with _session() as session:
        record = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.primary_key == "O-1",
            )
        )
        assert record is not None
        assert record.data["status"] == "draft"
        assert record.data["createdAt"] == "2026-10-29T10:00:00Z"
        assert record.title == "ORD-1002"


def test_relationship_materialization_is_idempotent_both_directions(
    project_context: ProjectContext,
) -> None:
    _create_supplier(project_context, "S-1")
    columns = ["orderId", "orderNumber", "status", "supplierId", "totalAmount", "createdAt"]
    mapping = {column: column for column in columns}
    content = _csv(
        [
            _order_row("O-1", "ORD-1001", supplier_id="S-1"),
            _order_row("O-2", "ORD-1002", supplier_id="S-1"),
        ],
        columns,
    )

    first = _run(
        project_context,
        _create_job(project_context, content, mapping=mapping, materialize_links=True),
    )
    assert first.status == "succeeded"
    assert first.stats["linksCreated"] == 2

    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ObjectLink)
                .where(
                    ObjectLink.project_id == project_context.project_id,
                    ObjectLink.link_type == "OrderSupplier",
                )
            )
            == 2
        )

    second = _run(
        project_context,
        _create_job(
            project_context,
            content,
            mapping=mapping,
            mode="upsert",
            materialize_links=True,
        ),
    )
    assert second.status == "succeeded"
    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ObjectLink)
                .where(
                    ObjectLink.project_id == project_context.project_id,
                    ObjectLink.link_type == "OrderSupplier",
                )
            )
            == 2
        )

    _create_order(project_context, "O-3", "ORD-1003", supplier_id="S-2")
    supplier_columns = ["supplierId", "name", "status", "riskTier"]
    supplier_content = _csv([_supplier_row("S-2", "Supplier S-2")], supplier_columns)
    with _session() as session:
        supplier_job = ImportService(session, storage=project_context.storage).create_import(
            project_context.project_id,
            "Supplier",
            "suppliers.csv",
            supplier_content,
            {column: column for column in supplier_columns},
            "upsert",
            True,
            project_context.principal,
        )
    supplier_result = _run(project_context, supplier_job.id)
    assert supplier_result.status == "succeeded"
    assert supplier_result.stats["linksCreated"] == 1
    with _session() as session:
        link = session.scalar(
            select(ObjectLink).where(
                ObjectLink.project_id == project_context.project_id,
                ObjectLink.link_type == "OrderSupplier",
                ObjectLink.to_object_id
                == session.scalar(
                    select(ObjectRecord.id).where(
                        ObjectRecord.project_id == project_context.project_id,
                        ObjectRecord.primary_key == "S-2",
                    )
                ),
            )
        )
        assert link is not None


def test_cancel_queued_job_and_finished_job_conflict(project_context: ProjectContext) -> None:
    columns = ["orderId", "orderNumber", "status", "supplierId", "totalAmount", "createdAt"]
    content = _csv([_order_row("O-9", "ORD-9000")], columns)
    mapping = {column: column for column in columns}
    import_id = _create_job(project_context, content, mapping=mapping)

    with _session() as session:
        cancelled = ImportService(session, storage=project_context.storage).cancel_import(
            project_context.project_id, import_id, project_context.principal
        )
    assert cancelled.status == "cancelled"
    assert cancelled.finished_at is not None
    assert cancelled.cancel_requested_at is not None

    job = _run(project_context, import_id)
    assert job.status == "cancelled"
    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ObjectRecord)
                .where(
                    ObjectRecord.project_id == project_context.project_id,
                    ObjectRecord.object_type == "Order",
                )
            )
            == 0
        )
        with pytest.raises(ImportNotCancellable):
            ImportService(session, storage=project_context.storage).cancel_import(
                project_context.project_id, import_id, project_context.principal
            )


def test_mapping_validation_and_cross_tenant_isolation(
    project_context: ProjectContext,
) -> None:
    content = b"orderId,orderNumber\nO-1,ORD-1\n"
    with _session() as session, pytest.raises(ImportMappingInvalid):
        ImportService(session, storage=project_context.storage).create_import(
            project_context.project_id,
            "Order",
            "orders.csv",
            content,
            {"orderId": "orderId"},
            "insert",
            False,
            project_context.principal,
        )

    columns = ["orderId", "orderNumber", "status", "supplierId", "totalAmount", "createdAt"]
    import_id = _create_job(
        project_context,
        _csv([_order_row("O-1", "ORD-1001")], columns),
        mapping={column: column for column in columns},
    )
    outsider = Principal(
        subject="outsider",
        actor_type=ActorType.USER,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    with _session() as session, pytest.raises(ProjectNotFound):
        ImportService(session, storage=project_context.storage).get_import(
            project_context.project_id, import_id, outsider
        )


def test_import_file_metadata_and_retention(project_context: ProjectContext) -> None:
    columns = ["orderId", "orderNumber", "status", "supplierId", "totalAmount", "createdAt"]
    content = _csv([_order_row("O-1", "ORD-1001")], columns)
    import_id = _create_job(
        project_context,
        content,
        mapping={column: column for column in columns},
    )
    with _session() as session:
        job = session.get(ImportJob, import_id)
        assert job is not None
        assert job.file_size == len(content)
        assert job.filename == "orders.csv"
        assert job.expires_at > job.created_at
        stored = project_context.storage.get(job.storage_key)
        assert stored == content


def test_purge_expired_files_keeps_job_and_error_history(
    project_context: ProjectContext,
) -> None:
    columns = ["orderId", "orderNumber", "status", "supplierId", "totalAmount", "createdAt"]
    content = _csv(
        [
            _order_row("O-1", "ORD-1001"),
            _order_row("O-2", "ORD-1002", status="nope"),
        ],
        columns,
    )
    import_id = _create_job(
        project_context,
        content,
        mapping={column: column for column in columns},
    )
    job = _run(project_context, import_id)
    assert job.status == "partial"

    with _session() as session:
        record = session.get(ImportJob, import_id)
        assert record is not None
        storage_key = record.storage_key
        record.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        session.commit()

    with _session() as session:
        purged = ImportService(session, storage=project_context.storage).purge_expired_files()
    assert purged == 1
    with pytest.raises(FileNotFoundError):
        project_context.storage.get(storage_key)

    with _session() as session:
        record = session.get(ImportJob, import_id)
        assert record is not None
        assert record.file_purged_at is not None
        assert (
            session.scalar(
                select(func.count())
                .select_from(ImportJobError)
                .where(ImportJobError.import_job_id == import_id)
            )
            == 1
        )
        assert ImportService(session, storage=project_context.storage).purge_expired_files() == 0
