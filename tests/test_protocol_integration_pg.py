"""PostgreSQL end-to-end tests for generic JDBC/OData connectors."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.integration_service import IntegrationService
from odp_db.models import (
    Connection,
    ObjectMapping,
    ObjectRecord,
    OutboxEvent,
    Project,
    Tenant,
)
from odp_db.ontology_service import OntologyService
from odp_db.outbox_service import deliver_event

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run connector PostgreSQL tests",
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("connections"):
            pytest.skip("integration migrations are not applied")
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="connector-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"conn-{tenant_id.hex[:12]}", name="Connector Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"conn-{project_id.hex[:12]}",
                name="Connector Project",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, principal)
        service.publish(project_id, install.revision, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(
                text("DELETE FROM job_queue WHERE payload->>'projectId' = :pid"),
                {"pid": str(project_id)},
            )
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def _create_mapping_session(context: Context) -> uuid.UUID:
    with _session() as session:
        service = IntegrationService(session)
        connection = service.create_connection(
            context.project_id,
            name="Oracle ERP",
            type="jdbc",
            config={
                "driver": "mock",
                "url": "mock://oracle-erp",
                "tables": ["refund_feed"],
                "fixture": {
                    "refund_feed": [
                        {
                            "refundId": "RF-JDBC-1",
                            "refundNumber": "REF-JDBC-1",
                            "amount": '{"amount": "50.00", "currency": "CNY"}',
                            "status": "pending",
                            "reason": "表面划伤需要返修",
                            "requestedAt": "2026-12-01T10:00:00Z",
                            "orderId": "O-JDBC-1",
                            "updatedAt": "2026-12-01",
                        }
                    ]
                },
            },
            secret_ref=None,
            principal=context.principal,
        )
        assert service.test_connection(context.project_id, connection.id, context.principal).status == "active"
        dataset = service.create_dataset(
            context.project_id,
            connection_id=connection.id,
            name="Refund feed",
            kind="table",
            physical_ref="refund_feed",
            config={},
            principal=context.principal,
        )
        profiled = service.profile_dataset(context.project_id, dataset.id, context.principal)
        assert "refundId" in [column.name for column in profiled.columns]
        payload = {
            "objectType": "Refund",
            "datasetId": str(dataset.id),
            "keyColumn": "refundId",
            "mode": "incremental",
            "watermarkColumn": "updatedAt",
            "properties": [
                {"propertyName": "refundId", "columnName": "refundId"},
                {"propertyName": "refundNumber", "columnName": "refundNumber"},
                {
                    "propertyName": "amount",
                    "columnName": "amount",
                    "transform": {"kind": "json"},
                },
                {"propertyName": "status", "columnName": "status"},
                {"propertyName": "reason", "columnName": "reason"},
                {"propertyName": "requestedAt", "columnName": "requestedAt"},
                {"propertyName": "orderId", "columnName": "orderId"},
            ],
        }
        mapping = service.create_mapping(context.project_id, payload, context.principal)
        validation = service.validate_mapping(mapping.id, context.principal)
        assert validation.ok, validation.issues
        return mapping.id


def test_jdbc_profile_sync_incremental_and_lineage(context: Context) -> None:
    mapping_id = _create_mapping_session(context)
    with _session() as session:
        service = IntegrationService(session)
        run = service.sync_mapping(mapping_id, context.principal)
        assert run.status == "succeeded"
        assert run.stats.get("created", 0) >= 1
        stored = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == context.project_id,
                ObjectRecord.primary_key == "RF-JDBC-1",
            )
        )
        assert stored is not None and stored.data["reason"] == "表面划伤需要返修"
        mapping = session.scalar(select(ObjectMapping).where(ObjectMapping.id == mapping_id))
        assert mapping is not None and mapping.last_watermark
        graph = service.lineage(context.project_id, context.principal).to_dict()
        assert any(
            item.get("name") == "Oracle ERP"
            for item in graph.get("connections", [])
        )


def test_odata_side_effect_is_delivered_without_raw_sql(context: Context) -> None:
    with _session() as session:
        service = IntegrationService(session)
        connection = service.create_connection(
            context.project_id,
            name="SAP OData",
            type="odata",
            config={
                "driver": "mock",
                "baseUrl": "https://sap.example/odata",
                "allowedHosts": ["sap.example"],
                "tables": ["Refunds"],
                "fixture": {"Refunds": []},
            },
            secret_ref=None,
            principal=context.principal,
        )
        event = OutboxEvent(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            topic="odata.Refunds",
            status="pending",
            available_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
            idempotency_key="odata-writeback-1",
            payload={
                "type": "odata",
                "connectionId": str(connection.id),
                "operation": "upsert",
                "table": "Refunds",
                "keys": ["refundId"],
                "values": {"refundId": "RF-ODATA-1", "status": "done"},
            },
        )
        session.add(event)
        session.commit()
        response = deliver_event(event, connection=session.get(Connection, connection.id))
        assert response["kind"] == "odata"
        assert response["rowcount"] == 1
        stored = session.scalar(
            text("SELECT count(*) FROM connections WHERE type = 'odata'")
        )
        assert int(stored or 0) >= 1
