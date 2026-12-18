"""FDE-side ontology drafting from DDL / table schemas."""

from __future__ import annotations

import uuid
from pathlib import Path

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import (
    ValidationStage,
    load_json_schema,
    validate_pack_semantics,
    validate_schema,
)
from odp_db.ontology_assist_service import OntologyAssistService

DDL = """
CREATE TABLE sales_order (
  order_id VARCHAR(40) PRIMARY KEY NOT NULL,
  order_number TEXT NOT NULL,
  total_amount NUMERIC(18,2),
  created_at TIMESTAMP,
  supplier_id VARCHAR(40)
);
CREATE TABLE supplier (
  supplier_id VARCHAR(40) PRIMARY KEY NOT NULL,
  name TEXT NOT NULL,
  risk_tier VARCHAR(20)
);
ALTER TABLE sales_order ADD CONSTRAINT fk_supplier
  FOREIGN KEY (supplier_id) REFERENCES supplier(supplier_id);
"""

PACK_SCHEMA = Path(__file__).resolve().parents[1] / "schema" / "odp-ontology-pack.schema.json"


def validate_pack_document(pack: dict) -> object:
    return validate_schema(
        load_json_schema(PACK_SCHEMA), pack, stage=ValidationStage.PACK_SCHEMA
    ).merge(validate_pack_semantics(pack))


OWNER = Principal(
    subject="assist-test",
    actor_type=ActorType.DEVELOPMENT,
    roles=frozenset({Role.OWNER}),
    is_development=True,
)


class _FakeSession:
    def get(self, _model: object, _key: object) -> object:
        return object()


def test_query_history_and_mapping_produce_evidence_backed_drafts() -> None:
    result = OntologyAssistService(_FakeSession()).suggest(
        uuid.uuid4(),
        OWNER,
        ddl=DDL,
        query_history=["revenue by supplier", "revenue last month", "revenue by region"],
        mapping_hints=[{"propertyName": "supplierRisk", "columnName": "risk_tier"}],
    )
    assert result["applicable"] is True
    concepts = result["spec"]["semanticConcepts"]
    assert any(item["apiName"] == "revenue" for item in concepts)
    assert any(item["apiName"] == "supplierrisk" for item in concepts)
    assert any(item["kind"] == "query_history" for item in result["evidence"])
    pages = result["spec"]["knowledgePages"]
    assert pages and all(page["status"] == "draft" for page in pages)
    assert validate_pack_document(result["pack"]).ok  # type: ignore[attr-defined]


def test_parse_ddl_into_valid_pack() -> None:
    result = OntologyAssistService(_FakeSession()).suggest(
        uuid.uuid4(), OWNER, ddl=DDL
    )
    assert result["sourceTables"] == 2
    assert validate_pack_document(result["pack"]).ok
    names = {item["apiName"] for item in result["spec"]["objectTypes"]}
    assert {"SalesOrder", "Supplier"} <= names
    assert any(item["apiName"] == "SalesOrderSupplier" for item in result["spec"]["linkTypes"])
    assert any(
        item["kind"] == "objectType" and item["confidence"] >= 0.9
        for item in result["suggestions"]
    )


def test_structured_tables_are_supported() -> None:
    result = OntologyAssistService(_FakeSession()).suggest(
        uuid.uuid4(),
        OWNER,
        tables=[
            {
                "name": "machine",
                "columns": [
                    {"name": "machineId", "type": "text", "primaryKey": True},
                    {"name": "name", "type": "text", "required": True},
                ],
            }
        ],
    )
    assert result["applicable"]
    assert result["spec"]["objectTypes"][0]["apiName"] == "Machine"
