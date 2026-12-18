"""PostgreSQL tests for open-format ontology exchange (E2)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.models import Project, Tenant
from odp_db.ontology_exchange_service import ExchangeError, OntologyExchangeService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run ontology exchange PG tests"
)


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
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="exchange-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"exchange-{tenant_id.hex[:12]}", name="Exchange Tenant"))
        session.flush()
        session.add(Project(id=project_id, tenant_id=tenant_id, slug="demo", name="Demo"))
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        pack = load_document(PACK_PATH)
        pack["spec"]["semanticConcepts"] = [
            {
                "apiName": "activeCustomerConcept",
                "displayName": "Active customer",
                "description": "Customer with fulfilled orders",
                "terms": ["active customer", "付费客户"],
                "objectType": "Order",
            }
        ]
        install = service.import_pack(project_id, pack, None, principal)
        service.publish(project_id, install.revision, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_export_is_deterministic_and_open(context: Context) -> None:
    with _session() as session:
        service = OntologyExchangeService(session)
        ossie = service.export(context.project_id, "ossie")
        assert service.export(context.project_id, "ossie") == ossie
        document = yaml.safe_load(ossie)
        assert document["kind"] == "Ontology"
        assert any(item["name"] == "Refund" for item in document["concepts"])
        assert any(item["name"] == "activeCustomerConcept" for item in document["concepts"])

        turtle = service.export(context.project_id, "turtle")
        assert "odp:Refund a owl:Class" in turtle
        assert "odp:OrderRefund a owl:ObjectProperty" in turtle
        assert "skos:altLabel" in turtle
        with pytest.raises(ExchangeError):
            service.export(context.project_id, "json")


def test_import_creates_draft_only(context: Context) -> None:
    with _session() as session:
        service = OntologyExchangeService(session)
        ossie = yaml.safe_dump(
            {
                "apiVersion": "ossie/v1alpha1",
                "kind": "Ontology",
                "concepts": [
                    {
                        "name": "importedConcept",
                        "label": "Imported concept",
                        "kind": "BusinessConcept",
                        "synonyms": ["imported"],
                    }
                ],
                "mappings": [],
            }
        )
        result = service.import_content(context.project_id, "ossie", ossie, context.principal)
        assert result["published"] is False
        assert result["addedConcepts"] == ["importedConcept"]

        draft = session.execute(
            text(
                "SELECT schema_json FROM ontology_versions WHERE project_id = :pid AND status = 'draft'"
            ),
            {"pid": context.project_id},
        ).scalar_one()
        assert any(
            item["apiName"] == "importedConcept"
            for item in draft["spec"]["semanticConcepts"]
        )
        published = session.execute(
            text(
                "SELECT schema_json FROM ontology_versions WHERE project_id = :pid AND status = 'published'"
            ),
            {"pid": context.project_id},
        ).scalar_one()
        assert not any(
            item["apiName"] == "importedConcept"
            for item in published["spec"].get("semanticConcepts", [])
        )
        audit = session.scalar(
            text(
                "SELECT event_type FROM audit_events WHERE event_type = 'ontology.external_imported' LIMIT 1"
            )
        )
        assert audit == "ontology.external_imported"
        with pytest.raises(ExchangeError):
            service.import_content(context.project_id, "json", "{}", context.principal)
