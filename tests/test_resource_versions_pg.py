"""PostgreSQL tests for per-resource version history and rollback (D7)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.models import AuditEvent, OntologyVersion, Project, Tenant
from odp_db.ontology_service import OntologyService
from odp_db.resource_version_service import (
    ResourceRevisionConflict,
    ResourceVersionError,
    ResourceVersionNotFound,
    ResourceVersionService,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run resource version PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _automation(name: str, title: str) -> dict[str, object]:
    return {
        "apiName": name,
        "displayName": name,
        "objectType": "Refund",
        "enabled": True,
        "condition": {
            "kind": "allOf",
            "conditions": [
                {
                    "kind": "threshold",
                    "property": "status",
                    "operator": "eq",
                    "value": "pending",
                }
            ],
        },
        "effects": [{"type": "notify", "title": title, "message": "$primaryKey"}],
    }


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="resource-version-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"rv-{tenant_id.hex[:12]}", name="RV Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"rv-{project_id.hex[:12]}",
                name="RV Project",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        pack = load_document(PACK_PATH)
        pack["spec"]["automations"] = [
            _automation("refundWatch", "v1 title"),
            _automation("otherWatch", "unchanged"),
        ]
        install = service.import_pack(project_id, pack, None, principal)
        service.publish(project_id, install.revision, principal)
        draft = service.get_draft(project_id, principal)
        changed = copy.deepcopy(draft.schema_json)
        changed["spec"]["automations"][0]["effects"][0]["title"] = "v2 title"
        updated = service.put_draft(project_id, changed, draft.revision, principal)
        service.publish(project_id, updated.revision, principal)
    try:
        yield Context(project_id, principal)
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


def test_history_diff_and_standalone_rollback(context: Context) -> None:
    with _session() as session:
        service = ResourceVersionService(session)
        versions = service.list_versions(
            context.project_id, "automations", "refundWatch", context.principal
        )
        assert [entry.version for entry in versions] == [3, 2, 1]
        assert all(entry.found for entry in versions)
        assert versions[0].status == "draft"
        assert len(versions[1].config["effects"]) == 1

        diff = service.diff_versions(
            context.project_id, "automations", "refundWatch", 1, 2, context.principal
        )
        assert diff["before"]["effects"][0]["title"] == "v1 title"
        assert diff["after"]["effects"][0]["title"] == "v2 title"
        assert any("effects" in change["path"] for change in diff["changes"])

        draft = session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == context.project_id,
                OntologyVersion.status == "draft",
            )
        )
        expected_revision = draft.revision if draft else 2
        result = service.rollback(
            context.project_id,
            "automations",
            "refundWatch",
            1,
            expected_revision,
            context.principal,
        )
        assert result["rolledBackFromVersion"] == 1
        assert result["resource"]["effects"][0]["title"] == "v1 title"

        current = session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == context.project_id,
                OntologyVersion.status == "draft",
            )
        )
        assert current is not None
        automations = {item["apiName"]: item for item in current.schema_json["spec"]["automations"]}
        assert automations["refundWatch"]["effects"][0]["title"] == "v1 title"
        assert automations["otherWatch"]["effects"][0]["title"] == "unchanged"
        assert current.change_summary["resourceRollback"]["apiName"] == "refundWatch"

        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.event_type == "schema.resource_rollback_started"
            )
        )
        assert audit is not None and audit.resource_id == "refundWatch"

        with pytest.raises(ResourceRevisionConflict):
            service.rollback(
                context.project_id, "automations", "refundWatch", 1, 1, context.principal
            )
        with pytest.raises(ResourceVersionNotFound):
            service.rollback(
                context.project_id, "automations", "missingWatch", 1, 999, context.principal
            )
        with pytest.raises(ResourceVersionError):
            service.list_versions(context.project_id, "objectTypes", "Refund", context.principal)
